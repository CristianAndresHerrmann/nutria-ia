"""Ingesta del corpus del RAG (T48; DA-55, puntos 6 a 8), sobre un corpus procesado
falso, con el formato de `corpus.procesar`.

La lectura del corpus (hashes, repetidos, oraciones) se prueba sin base. Lo que escribe
en `nutria_rag` lleva el marcador `integracion` (`npm run test:ia:integracion`) y corre
dentro de una transacción que se deshace: no toca el corpus ingerido en local. Los
embeddings son falsos y determinísticos: el modelo real se prueba en test_embeddings.py.
"""

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import psycopg
import pytest

from app.rag import esquema, ingesta

DOCUMENTOS = [
    {
        "document_id": "90",
        "clave": "PRU",
        "titulo": "Guía de prueba",
        "organismo": "Organismo de prueba",
        "anio": 2026,
        "idioma": "es",
        "alcance": "diabetes",
        "licencia": "CC BY 4.0",
        "url": "https://example.org/guia",
        "url_pdf": "https://example.org/guia.pdf",
        "sha256": "a" * 64,
    },
    {
        "document_id": "91",
        "clave": None,
        "titulo": "Test guideline",
        "organismo": "Test organization",
        "anio": 2025,
        "idioma": "en",
        "alcance": "general",
        "licencia": "CC BY-NC-SA 3.0 IGO",
        "url": "https://example.org/guideline",
        "url_pdf": "https://example.org/guideline.pdf",
        "sha256": "b" * 64,
    },
]
PAGINAS = {
    "90": [
        (1, "texto", False, "## Verduras\n\nComer verduras todos los días. Elegir las de estación.\n\n- Lavarlas con agua segura."),
        (2, "ocr", True, "| Grupo | Porción |\n|---|---|\n| Frutas | 2 a 3 |"),
        (3, "texto", False, ""),
        # Mismo texto que la p. 1 bajo otra sección: se descarta.
        (4, "texto", False, "## Repetido\n\nComer verduras todos los días. Elegir las de estación.\n\n- Lavarlas con agua segura."),
    ],
    "91": [(7, "texto", False, "## Water\n\nDrink water every day instead of sugary drinks.")],
}


def preparar_corpus(datos: Path, version: str = "corpus-prueba") -> Path:
    procesado = datos / version / "procesado"
    (procesado / "documentos").mkdir(parents=True)
    entradas = []
    for documento in DOCUMENTOS:
        nombre = f"{documento['document_id']}-{documento['clave']}" if documento["clave"] else documento["document_id"]
        archivo = procesado / "documentos" / f"{nombre}.jsonl"
        filas = [
            {"corpus_version": version, "document_id": documento["document_id"], "clave": documento["clave"],
             "pagina_pdf": n, "metodo": metodo, "corregido": corregido, "texto": texto}
            for n, metodo, corregido, texto in PAGINAS[documento["document_id"]]
        ]
        archivo.write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas), encoding="utf-8")
        entradas.append(
            documento | {"nombre": nombre, "archivo": f"documentos/{nombre}.jsonl",
                         "sha256_archivo": hashlib.sha256(archivo.read_bytes()).hexdigest()}
        )
    manifiesto = {"corpus_version": version, "fecha": "2026-12-08", "documentos": entradas}
    (procesado / "manifiesto.json").write_text(json.dumps(manifiesto, ensure_ascii=False), encoding="utf-8")
    return procesado


class EmbeddingsFalsos:
    """Un vector unitario de 384 dimensiones que depende solo del texto."""

    def embed_documents(self, texts):
        vectores = []
        for texto in texts:
            semilla = int.from_bytes(hashlib.sha256(texto.encode()).digest()[:8], "big")
            v = np.random.default_rng(semilla).standard_normal(384)
            vectores.append((v / np.linalg.norm(v)).tolist())
        return vectores


# --- Lectura del corpus, sin base -------------------------------------------------


def test_leer_arma_documentos_fragmentos_y_oraciones(tmp_path):
    corpus = ingesta.leer(preparar_corpus(tmp_path))
    assert corpus.version == "corpus-prueba"
    assert [d.id for d in corpus.documentos] == ["90", "91"]
    assert corpus.paginas_con_texto == 4
    textos = {f.fragmento.texto: f for f in corpus.fragmentos}
    primero = textos["Comer verduras todos los días. Elegir las de estación.\n\n- Lavarlas con agua segura."]
    assert primero.oraciones == [
        "Comer verduras todos los días.",
        "Elegir las de estación.",
        "- Lavarlas con agua segura.",
    ]
    assert primero.texto_vectorizado.startswith("Guía de prueba › Verduras › Comer verduras")
    tabla = next(f for f in corpus.fragmentos if f.fragmento.pagina_pdf == 2)
    assert tabla.oraciones == ["| Grupo | Porción |", "| Frutas | 2 a 3 |"]
    # La p. 2 empieza sin encabezado: sigue en la sección de la p. 1.
    assert tabla.fragmento.seccion == "Verduras"
    assert (tabla.fragmento.metodo, tabla.fragmento.corregido) == ("ocr", True)


def test_leer_descarta_los_fragmentos_con_el_mismo_texto(tmp_path):
    corpus = ingesta.leer(preparar_corpus(tmp_path))
    assert corpus.repetidos == 1
    assert len(corpus.fragmentos) == 3
    assert len({f.fragmento.texto for f in corpus.fragmentos}) == 3
    assert 4 not in {f.fragmento.pagina_pdf for f in corpus.fragmentos}


def test_un_archivo_que_no_coincide_con_el_manifiesto_frena_la_ingesta(tmp_path, monkeypatch):
    procesado = preparar_corpus(tmp_path)
    with (procesado / "documentos" / "91.jsonl").open("a", encoding="utf-8") as archivo:
        archivo.write("\n")
    with pytest.raises(ingesta.CorpusInvalido, match="SHA-256 de 91.jsonl"):
        ingesta.leer(procesado)
    # main no llega a conectarse: la URL no apunta a ninguna base.
    monkeypatch.setenv("RAG_INGEST_DATABASE_URL", "postgresql://nadie@127.0.0.1:1/ninguna")
    assert ingesta.main(["--datos", str(tmp_path), "--version", "corpus-prueba"]) == 1


def test_sin_manifiesto_no_ingiere_nada(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_INGEST_DATABASE_URL", "postgresql://nadie@127.0.0.1:1/ninguna")
    assert ingesta.main(["--datos", str(tmp_path), "--version", "corpus-inexistente"]) == 1


def test_sin_url_de_la_base_sale_con_error(monkeypatch):
    monkeypatch.delenv("RAG_INGEST_DATABASE_URL", raising=False)
    assert ingesta.main([]) == 2


# --- Escritura en nutria_rag ------------------------------------------------------


@pytest.fixture
def conexion():
    url = os.environ.get("RAG_INGEST_DATABASE_URL")
    if not url:
        pytest.fail("Falta RAG_INGEST_DATABASE_URL: correr con `npm run test:ia:integracion` desde nutria/")
    esquema.aplicar(url)
    with psycopg.connect(url) as conexion, conexion.transaction(force_rollback=True):
        yield conexion


def contar(conexion, tabla: str, version: str) -> int:
    return conexion.execute(f"SELECT count(*) FROM {tabla} WHERE version_corpus = %s", (version,)).fetchone()[0]


def preparar(datos: Path, version: str = "corpus-prueba"):
    corpus = ingesta.leer(preparar_corpus(datos, version))
    return corpus, ingesta.vectorizar(corpus, EmbeddingsFalsos())


@pytest.mark.integracion
def test_dos_ingestas_seguidas_dejan_la_misma_cantidad_de_fragmentos(conexion, tmp_path):
    corpus, vectores = preparar(tmp_path)
    primera = ingesta.ingerir(conexion, corpus, vectores)
    segunda = ingesta.ingerir(conexion, corpus, vectores)
    assert primera.fragmentos == segunda.fragmentos == 3
    assert contar(conexion, "fragmento", "corpus-prueba") == 3
    assert contar(conexion, "documento", "corpus-prueba") == 2


@pytest.mark.integracion
def test_una_version_nueva_reemplaza_a_la_anterior(conexion, tmp_path):
    ingesta.ingerir(conexion, *preparar(tmp_path / "a", "corpus-prueba"))
    ingesta.ingerir(conexion, *preparar(tmp_path / "b", "corpus-prueba-2"))
    versiones = conexion.execute("SELECT DISTINCT version_corpus FROM fragmento").fetchall()
    assert versiones == [("corpus-prueba-2",)]
    assert conexion.execute("SELECT DISTINCT version_corpus FROM documento").fetchall() == versiones


@pytest.mark.integracion
def test_cada_fragmento_queda_con_su_idioma_tsvector_oraciones_y_modelo(conexion, tmp_path):
    ingesta.ingerir(conexion, *preparar(tmp_path))
    filas = conexion.execute(
        """
        SELECT f.documento_id, f.config_ts::text, f.tsv::text, f.oraciones, f.modelo_embeddings,
               f.alcance, f.seccion, f.pagina_pdf, vector_dims(f.embedding), d.clave
        FROM fragmento f JOIN documento d ON d.id = f.documento_id
        ORDER BY f.documento_id, f.pagina_pdf
        """
    ).fetchall()
    assert [(f[0], f[1], f[7]) for f in filas] == [("90", "spanish", 1), ("90", "spanish", 2), ("91", "english", 7)]
    assert "'verdur'" in filas[0][2]  # raíz en español
    assert "'drink'" in filas[2][2]  # raíz en inglés
    assert filas[0][3] == ["Comer verduras todos los días.", "Elegir las de estación.", "- Lavarlas con agua segura."]
    assert {f[4] for f in filas} == {"intfloat/multilingual-e5-small@614241f"}
    assert [(f[5], f[6]) for f in filas] == [("diabetes", "Verduras"), ("diabetes", "Verduras"), ("general", "Water")]
    assert {f[8] for f in filas} == {384}
    assert [f[9] for f in filas] == ["PRU", "PRU", None]
