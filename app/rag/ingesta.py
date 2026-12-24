"""Ingesta del corpus del RAG en `nutria_rag` (T48; DA-55, puntos 6 a 8).

Uso, desde la raíz `nutria/`: `npm run rag:ingesta` (corpus vigente) o
`npm run rag:ingesta -- --version corpus-vN`. Corre en el contenedor `ia-rag`, con
`datos-rag/` montado en solo lectura, una vez por versión del corpus; no corre al
arrancar el servicio.

1. Lee el corpus procesado de `corpus.procesar` (T82):
   `<datos>/<version>/procesado/manifiesto.json` y `documentos/<nombre>.jsonl`, y
   verifica el SHA-256 de cada archivo contra el manifiesto. El del PDF ya se verificó
   en la extracción, y a la VM de staging se copia solo `procesado/`.
2. Fragmenta (`app.rag.fragmentado`), divide en oraciones (`app.rag.oraciones`) y
   descarta los fragmentos con el mismo texto dentro de la versión.
3. Vectoriza con e5-small (`app.rag.embeddings`) el texto documento › sección › texto.
4. En una sola transacción, con el rol dueño (`RAG_INGEST_DATABASE_URL`), reemplaza el
   corpus anterior por el nuevo: una sola versión a la vez. El `tsvector` lo arma
   Postgres con la configuración del idioma de cada documento (`config_ts`).

Correrla dos veces con la misma versión deja el mismo resultado.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import psycopg
from langchain_core.embeddings import Embeddings
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb

from app.rag import oraciones
from app.rag.embeddings import DIMENSIONES, MODELO_EMBEDDINGS, E5Embeddings
from app.rag.fragmentado import Fragmento, Pagina, fragmentar
from corpus.manifiesto import DATOS_POR_DEFECTO, VERSION_VIGENTE

# Clave arbitraria del lock de la transacción, propia de este script.
LOCK = 48_0001
CONFIG_TS = {"es": "spanish", "en": "english"}
SEPARADOR = " › "


class CorpusInvalido(Exception):
    """El corpus procesado no está completo o no coincide con su manifiesto."""


@dataclass(frozen=True)
class Documento:
    id: str
    clave: str | None
    titulo: str
    organismo: str
    anio: int
    idioma: str
    alcance: str
    licencia: str
    url: str
    url_pdf: str
    sha256: str


@dataclass(frozen=True)
class FragmentoListo:
    fragmento: Fragmento
    documento: Documento
    oraciones: list[str]
    texto_vectorizado: str


@dataclass(frozen=True)
class Corpus:
    version: str
    documentos: list[Documento]
    fragmentos: list[FragmentoListo]
    paginas_con_texto: int
    repetidos: int


@dataclass(frozen=True)
class Resultado:
    version: str
    documentos: int
    fragmentos: int


def _sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def texto_vectorizado(documento: Documento, fragmento: Fragmento) -> str:
    """Documento › sección › texto: el encabezado ubica el fragmento aunque su texto no
    nombre la patología (DA-55, punto 6)."""
    partes = [documento.titulo, fragmento.seccion, fragmento.texto]
    return SEPARADOR.join(p for p in partes if p)


def leer(procesado: Path) -> Corpus:
    """Lee y prepara el corpus procesado, sin vectorizar ni tocar la base."""
    ruta_manifiesto = procesado / "manifiesto.json"
    if not ruta_manifiesto.is_file():
        raise CorpusInvalido(f"No está {ruta_manifiesto}: ¿se corrió `npm run corpus:procesar`?")
    manifiesto = json.loads(ruta_manifiesto.read_text(encoding="utf-8"))
    version = manifiesto["corpus_version"]

    documentos: list[Documento] = []
    fragmentos: list[FragmentoListo] = []
    vistos: set[str] = set()
    paginas_con_texto = repetidos = 0
    for datos in manifiesto["documentos"]:
        ruta = procesado / datos["archivo"]
        if not ruta.is_file():
            raise CorpusInvalido(f"Falta {ruta}, que el manifiesto lista")
        if _sha256(ruta) != datos["sha256_archivo"]:
            raise CorpusInvalido(f"El SHA-256 de {ruta.name} no coincide con el manifiesto")
        if datos["idioma"] not in CONFIG_TS:
            raise CorpusInvalido(f"Idioma sin configuración de búsqueda: {datos['idioma']!r}")
        documento = Documento(
            id=datos["document_id"],
            clave=datos["clave"],
            titulo=datos["titulo"],
            organismo=datos["organismo"],
            anio=int(datos["anio"]),
            idioma=datos["idioma"],
            alcance=datos["alcance"],
            licencia=datos["licencia"],
            url=datos["url"],
            url_pdf=datos["url_pdf"],
            sha256=datos["sha256"],
        )
        documentos.append(documento)

        paginas: list[Pagina] = []
        for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), start=1):
            if not linea.strip():
                continue
            fila = json.loads(linea)
            if fila["corpus_version"] != version or fila["document_id"] != documento.id:
                raise CorpusInvalido(f"{ruta.name}, línea {numero}: no es de {documento.id} en {version}")
            paginas.append(
                Pagina(
                    pagina_pdf=fila["pagina_pdf"],
                    metodo=fila["metodo"],
                    corregido=fila["corregido"],
                    texto=fila["texto"],
                )
            )
        paginas_con_texto += sum(1 for p in paginas if p.texto.strip())

        for fragmento in fragmentar(documento.id, paginas):
            if fragmento.texto in vistos:
                repetidos += 1
                continue
            vistos.add(fragmento.texto)
            fragmentos.append(
                FragmentoListo(
                    fragmento=fragmento,
                    documento=documento,
                    oraciones=oraciones.dividir(fragmento.texto),
                    texto_vectorizado=texto_vectorizado(documento, fragmento),
                )
            )
    return Corpus(version, documentos, fragmentos, paginas_con_texto, repetidos)


def vectorizar(corpus: Corpus, embeddings: Embeddings) -> list[np.ndarray]:
    vectores = embeddings.embed_documents([f.texto_vectorizado for f in corpus.fragmentos])
    resultado = [np.asarray(v, dtype=np.float32) for v in vectores]
    if len(resultado) != len(corpus.fragmentos) or any(v.shape != (DIMENSIONES,) for v in resultado):
        raise ValueError(f"El modelo de embeddings no devolvió un vector de {DIMENSIONES} por fragmento")
    return resultado


def ingerir(
    conexion: psycopg.Connection,
    corpus: Corpus,
    vectores: list[np.ndarray],
    modelo: str = MODELO_EMBEDDINGS,
) -> Resultado:
    """Reemplaza el corpus de la base por `corpus`, en una transacción (o en un savepoint,
    si la conexión ya está en una)."""
    register_vector(conexion)
    with conexion.transaction():
        conexion.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        # Una sola versión a la vez: borra la anterior (los fragmentos, en cascada).
        conexion.execute("DELETE FROM documento")
        with conexion.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO documento (id, clave, version_corpus, titulo, organismo, anio, idioma,
                                       alcance, licencia, url, url_pdf, sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (d.id, d.clave, corpus.version, d.titulo, d.organismo, d.anio, d.idioma,
                     d.alcance, d.licencia, d.url, d.url_pdf, d.sha256)
                    for d in corpus.documentos
                ],
            )
            cursor.executemany(
                """
                INSERT INTO fragmento (documento_id, version_corpus, alcance, seccion, pagina_pdf,
                                       metodo, corregido, texto, oraciones, texto_vectorizado,
                                       embedding, config_ts, modelo_embeddings)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::regconfig, %s)
                ON CONFLICT (version_corpus, md5(texto)) DO NOTHING
                """,
                [
                    (f.documento.id, corpus.version, f.documento.alcance, f.fragmento.seccion,
                     f.fragmento.pagina_pdf, f.fragmento.metodo, f.fragmento.corregido,
                     f.fragmento.texto, Jsonb(f.oraciones), f.texto_vectorizado, vector,
                     CONFIG_TS[f.documento.idioma], modelo)
                    for f, vector in zip(corpus.fragmentos, vectores, strict=True)
                ],
            )
        fragmentos = conexion.execute(
            "SELECT count(*) FROM fragmento WHERE version_corpus = %s", (corpus.version,)
        ).fetchone()[0]
    return Resultado(corpus.version, len(corpus.documentos), fragmentos)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingesta del corpus del RAG en nutria_rag.")
    parser.add_argument("--datos", type=Path, default=DATOS_POR_DEFECTO, help="carpeta datos-rag/")
    parser.add_argument("--version", default=VERSION_VIGENTE, help=f"versión del corpus (por defecto {VERSION_VIGENTE})")
    args = parser.parse_args(argv)

    url = os.environ.get("RAG_INGEST_DATABASE_URL")
    if not url:
        print("Falta RAG_INGEST_DATABASE_URL (la arma el compose desde nutria-backend/.env).", file=sys.stderr)
        return 2

    inicio = time.monotonic()
    try:
        corpus = leer(args.datos / args.version / "procesado")
    except CorpusInvalido as error:
        print(f"Corpus inválido, no se ingiere nada: {error}", file=sys.stderr)
        return 1
    print(
        f"{corpus.version}: {len(corpus.documentos)} documentos, {corpus.paginas_con_texto} páginas con texto, "
        f"{len(corpus.fragmentos)} fragmentos ({corpus.repetidos} repetidos descartados). Vectorizando…",
        flush=True,
    )
    vectores = vectorizar(corpus, E5Embeddings())
    with psycopg.connect(url) as conexion:
        resultado = ingerir(conexion, corpus, vectores)
    print(
        f"Ingesta de {resultado.version}: {resultado.documentos} documentos y {resultado.fragmentos} fragmentos "
        f"en nutria_rag, con {MODELO_EMBEDDINGS}, en {time.monotonic() - inicio:.0f} s."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
