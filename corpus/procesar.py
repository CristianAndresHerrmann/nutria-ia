"""Arma el corpus procesado a partir del crudo de Docling (T82, DA-55 punto 9).

Uso, desde la raíz `nutria/`: `npm run corpus:procesar [-- --reporte]`.

1. Limpia cada página de texto: saca las marcas de imagen de Docling, decodifica
   las entidades HTML (`&amp;`), vuelve a unir las palabras partidas con un guion
   blando (U+00AD) y saca las líneas, fuera de las tablas, que
   coinciden enteras con un patrón de `limpieza` del documento (encabezados y
   pies). Las tablas no se tocan.
2. Reemplaza cada página que tiene archivo de corrección
   (`correcciones/<nombre>/pNNN.md`) por el texto corregido. Toda página con OCR,
   y toda página de `paginas_figura`, tiene que tenerlo.
   Después saca de cada página, corregida o no, los `bloques_excluidos` del
   documento: bloques de varias líneas que no son contenido de la guía.
3. Valida: están todas las páginas del manifiesto, ninguna página OCR o con
   figuras sin corrección, cada página citada contiene su fragmento de
   verificación, y ninguna tiene algo de `no_contiene` (cantidades, suplementos).
4. Si todo da bien, escribe `procesado/` (lo que lee la ingesta, T48, y lo único que
   se copia a la VM): `documentos/<nombre>.jsonl`, una línea por página, y
   `manifiesto.json`. Si algo falla, no escribe nada.

`--reporte` no escribe: lista las líneas que se repiten en muchas páginas de un
documento (candidatas a patrón de limpieza) y lo que falta para validar.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from corpus import manifiesto as mf

MARCA_IMAGEN = "<!-- image -->"
# Una línea que aparece en esta fracción de las páginas (y en 3 o más) es candidata a
# encabezado o pie.
FRACCION_REPETIDA = 0.3


class ErrorDeCorreccion(ValueError):
    pass


@dataclass(frozen=True)
class Pagina:
    pagina_pdf: int
    metodo: str
    corregido: bool
    texto: str


def es_fila_de_tabla(linea: str) -> bool:
    return linea.lstrip().startswith("|")


def limpiar(markdown: str, patrones: tuple[str, ...] | list[str]) -> str:
    compilados = [re.compile(p) for p in patrones]
    lineas = []
    for linea in markdown.splitlines():
        contenido = linea.strip()
        if contenido == MARCA_IMAGEN:
            continue
        if not es_fila_de_tabla(linea) and any(p.fullmatch(contenido) for p in compilados):
            continue
        lineas.append(linea.rstrip())
    texto = re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()
    # El guion blando (U+00AD) marca dónde el PDF partió una palabra a fin de línea, y
    # Docling lo deja seguido de un espacio: "ce­ reales" vuelve a ser "cereales".
    texto = re.sub(r"­-?[ ]*(?=\w)", "", texto).replace("­", "")
    # Docling escapa los caracteres especiales de HTML (`&` → `&amp;`).
    return html.unescape(texto)


def excluir_bloques(texto: str, patrones: tuple[str, ...] | list[str]) -> str:
    """Saca los bloques que coinciden con un patrón (multilínea: `^` y `$` son inicio y
    fin de línea, y `.` incluye el salto de línea)."""
    for patron in patrones:
        texto = re.sub(patron, "", texto, flags=re.MULTILINE | re.DOTALL)
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def leer_correccion(ruta: Path, pagina: int) -> str:
    """Devuelve el texto corregido. El archivo empieza con un front matter YAML."""
    contenido = ruta.read_text(encoding="utf-8")
    partes = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", contenido.replace("\r\n", "\n"), re.DOTALL)
    if not partes:
        raise ErrorDeCorreccion(f"{ruta}: falta el front matter (--- ... ---)")
    meta = yaml.safe_load(partes.group(1)) or {}
    if meta.get("pagina_pdf") != pagina:
        raise ErrorDeCorreccion(
            f"{ruta}: pagina_pdf {meta.get('pagina_pdf')!r} no coincide con el archivo ({pagina})"
        )
    if not meta.get("revisado"):
        raise ErrorDeCorreccion(f"{ruta}: falta la fecha de revisión (revisado)")
    texto = partes.group(2).strip()
    if meta.get("sin_texto") is True:
        # Una página que no dice nada (una foto): queda en el corpus, vacía.
        if texto:
            raise ErrorDeCorreccion(f"{ruta}: tiene sin_texto y también texto")
        return ""
    if not texto:
        raise ErrorDeCorreccion(f"{ruta}: el texto corregido está vacío (si la página no dice nada, sin_texto: true)")
    return texto


def normalizar(texto: str) -> str:
    """Para comparar fragmentos: sin énfasis Markdown, comillas unificadas, espacios simples."""
    texto = unicodedata.normalize("NFC", texto)
    texto = texto.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-"}))
    texto = re.sub(r"[*_`]", "", texto)
    return re.sub(r"\s+", " ", texto).strip().lower()


def leer_crudo(ruta: Path) -> dict[int, dict]:
    filas = {}
    with ruta.open(encoding="utf-8") as f:
        for linea in f:
            fila = json.loads(linea)
            filas[fila["pagina_pdf"]] = fila
    return filas


def procesar_documento(
    doc: mf.Documento, crudo: dict[int, dict], correcciones: Path
) -> tuple[list[Pagina], list[str]]:
    paginas: list[Pagina] = []
    errores: list[str] = []
    for n in doc.paginas:
        fila = crudo.get(n)
        if fila is None:
            errores.append(f"[{doc.nombre}] p. {n}: no está en el crudo (correr corpus:extraer)")
            continue
        metodo = doc.metodo(n)
        if fila["metodo"] != metodo:
            errores.append(
                f"[{doc.nombre}] p. {n}: el crudo es {fila['metodo']} y el manifiesto dice {metodo}"
                " (correr corpus:extraer)"
            )
            continue
        ruta = correcciones / doc.nombre / f"p{n:03d}.md"
        if ruta.is_file():
            try:
                texto = excluir_bloques(leer_correccion(ruta, n), doc.bloques_excluidos)
                paginas.append(Pagina(n, metodo, True, texto))
            except ErrorDeCorreccion as e:
                errores.append(f"[{doc.nombre}] {e}")
            continue
        if metodo == "ocr":
            errores.append(f"[{doc.nombre}] p. {n}: página con OCR sin corrección ({ruta.name})")
            continue
        if n in doc.paginas_figura:
            errores.append(f"[{doc.nombre}] p. {n}: página con figuras sin corrección ({ruta.name})")
            continue
        texto = excluir_bloques(limpiar(fila["markdown"], doc.limpieza), doc.bloques_excluidos)
        paginas.append(Pagina(n, metodo, False, texto))

    por_pagina = {p.pagina_pdf: p for p in paginas}
    for v in doc.verificaciones:
        if v.pagina not in doc.paginas:
            errores.append(f"[{doc.nombre}] verificación de la p. {v.pagina}, que no está incluida")
        elif v.pagina in por_pagina and normalizar(v.contiene) not in normalizar(
            por_pagina[v.pagina].texto
        ):
            errores.append(f"[{doc.nombre}] p. {v.pagina}: no contiene {v.contiene!r}")
    for p in paginas:
        for patron in doc.no_contiene:
            if hallado := re.search(patron, p.texto, flags=re.IGNORECASE):
                errores.append(
                    f"[{doc.nombre}] p. {p.pagina_pdf}: contiene {hallado.group()!r}, que tenía que quedar afuera"
                )
    return paginas, errores


def lineas_repetidas(doc: mf.Documento, paginas: list[Pagina]) -> list[tuple[int, str]]:
    """Líneas (con los números como #) que se repiten en muchas páginas de texto."""
    de_texto = [p for p in paginas if not p.corregido]
    conteo: Counter[str] = Counter()
    ejemplo: dict[str, str] = {}
    for p in de_texto:
        vistas = set()
        for linea in p.texto.splitlines():
            contenido = linea.strip()
            if not contenido or es_fila_de_tabla(linea):
                continue
            clave = re.sub(r"\d+", "#", contenido)
            if clave not in vistas:
                vistas.add(clave)
                conteo[clave] += 1
                ejemplo.setdefault(clave, contenido)
    minimo = max(3, int(len(de_texto) * FRACCION_REPETIDA))
    return [(n, ejemplo[c]) for c, n in conteo.most_common() if n >= minimo]


def sha256_archivo(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def escribir(salida: Path, manifiesto: mf.Manifiesto, resultado: dict, doclings: set[str]) -> Path:
    destino = salida / "procesado"
    temporal = salida / "procesado.tmp"
    if temporal.exists():
        shutil.rmtree(temporal)
    (temporal / "documentos").mkdir(parents=True)
    documentos = []
    for doc in manifiesto.documentos:
        ruta = temporal / "documentos" / f"{doc.nombre}.jsonl"
        with ruta.open("w", encoding="utf-8", newline="\n") as f:
            for p in resultado[doc.nombre]:
                fila = {
                    "corpus_version": manifiesto.version,
                    "document_id": doc.id,
                    "clave": doc.clave,
                    "pagina_pdf": p.pagina_pdf,
                    "metodo": p.metodo,
                    "corregido": p.corregido,
                    "texto": p.texto,
                }
                f.write(json.dumps(fila, ensure_ascii=False) + "\n")
        paginas = resultado[doc.nombre]
        documentos.append(
            {
                **doc.metadatos(),
                "nombre": doc.nombre,
                "archivo": f"documentos/{doc.nombre}.jsonl",
                "sha256_archivo": sha256_archivo(ruta),
                "paginas": len(paginas),
                "paginas_ocr": sum(p.metodo == "ocr" for p in paginas),
                "paginas_corregidas": sum(p.corregido for p in paginas),
            }
        )
    todas = [p for ps in resultado.values() for p in ps]
    resumen = {
        "corpus_version": manifiesto.version,
        "fecha": date.today().isoformat(),
        "docling": sorted(doclings),
        "total_paginas": len(todas),
        "paginas_por_metodo": dict(Counter(p.metodo for p in todas)),
        "paginas_corregidas": sum(p.corregido for p in todas),
        "documentos": documentos,
    }
    (temporal / "manifiesto.json").write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    # El corpus anterior se aparta antes de poner el nuevo, y se borra al final: si algo
    # falla en el medio (una carpeta en uso en Windows), no queda un procesado a medias.
    anterior = salida / "procesado.anterior"
    if anterior.exists():
        shutil.rmtree(anterior)
    if destino.exists():
        destino.rename(anterior)
    temporal.rename(destino)
    shutil.rmtree(anterior, ignore_errors=True)
    return destino


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--datos", type=Path, default=mf.DATOS_POR_DEFECTO)
    parser.add_argument("--manifiesto", type=Path, default=None)
    parser.add_argument("--reporte", action="store_true", help="lista repeticiones y faltantes; no escribe")
    args = parser.parse_args(argv)

    manifiesto = mf.cargar(args.manifiesto)
    salida = mf.directorio_version(args.datos, manifiesto)
    correcciones = salida / "correcciones"
    resultado: dict[str, list[Pagina]] = {}
    errores: list[str] = []
    doclings: set[str] = set()
    for doc in manifiesto.documentos:
        ruta_crudo = salida / "crudo" / f"{doc.nombre}.jsonl"
        if not ruta_crudo.is_file():
            errores.append(f"[{doc.nombre}] falta el crudo {ruta_crudo} (correr corpus:extraer)")
            continue
        ruta_meta = ruta_crudo.with_suffix(".meta.json")
        if ruta_meta.is_file():
            doclings.add(json.loads(ruta_meta.read_text(encoding="utf-8"))["docling"])
        paginas, errores_doc = procesar_documento(doc, leer_crudo(ruta_crudo), correcciones)
        resultado[doc.nombre] = paginas
        errores.extend(errores_doc)
        if args.reporte:
            for veces, linea in lineas_repetidas(doc, paginas):
                print(f"[{doc.nombre}] repetida en {veces} páginas: {linea!r}")

    total = sum(len(p) for p in resultado.values())
    for error in errores:
        print(f"ERROR {error}")
    if args.reporte:
        print(f"{total} de {manifiesto.total_paginas} páginas procesadas; {len(errores)} errores.")
        return 0
    if errores:
        print(f"{len(errores)} errores: no se escribió el corpus procesado.")
        return 1
    destino = escribir(salida, manifiesto, resultado, doclings)
    print(f"{total} páginas de {len(manifiesto.documentos)} documentos → {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
