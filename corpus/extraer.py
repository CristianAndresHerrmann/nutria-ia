"""Extrae con Docling las páginas incluidas del corpus (T82, DA-55 punto 9).

Uso, desde la raíz `nutria/`: `npm run corpus:extraer [-- --documento MAN] [--forzar]`.

Por documento:
- verifica el SHA-256 del PDF contra el manifiesto;
- extrae a Markdown, página por página, solo las páginas incluidas. Las de texto van
  sin OCR, para que ningún texto de OCR entre sin revisar en una página de texto. Las
  páginas imagen van con OCR de página completa (EasyOCR);
- escribe `crudo/<nombre>.jsonl` (una línea por página: `pagina_pdf`, `metodo`,
  `markdown`) y `crudo/<nombre>.meta.json`;
- para cada página con OCR deja en `revision/<nombre>/` la imagen de la página
  (`pNNN.png`) y el borrador del OCR (`pNNN.ocr.md`), que son la base del archivo de
  corrección. Lo mismo para cada página de `paginas_figura`, con el texto que sí
  extrajo Docling como borrador (`pNNN.texto.md`).

Una página sin capa de texto que el manifiesto no declare como OCR corta la
extracción. Una página de texto con imágenes grandes queda como aviso, para
revisarla a mano.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import sys
from datetime import date
from importlib.metadata import version
from pathlib import Path

import pypdfium2 as pdfium
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import EasyOcrOptions, PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption

from corpus import manifiesto as mf

# Menos caracteres que esto en la capa de texto: la página es imagen.
MIN_CARACTERES_TEXTO = 80
# Una imagen que cubre más que esta fracción de la página merece una mirada.
FRACCION_IMAGEN_AVISO = 0.3
DPI_REVISION = 200
# Páginas por conversión de Docling, para acotar la memoria.
PAGINAS_POR_TANDA = 20
PAGINAS_POR_TANDA_OCR = 5
# Cambia cuando cambia cómo se arma el crudo: un crudo de otro formato se rehace.
# 2: una conversión por página y el texto de las figuras (ver `convertir`).
FORMATO_CRUDO = 2


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def tramos(paginas: list[int], maximo: int) -> list[tuple[int, int]]:
    """Páginas consecutivas, de a `maximo`: [3, 4, 5, 9] con 2 → [(3, 4), (5, 5), (9, 9)].

    Docling guarda en memoria todas las páginas de una conversión: el Manual entero
    con OCR no entra en los 8 GB de Docker.
    """
    resultado: list[tuple[int, int]] = []
    for p in sorted(paginas):
        if resultado and p == resultado[-1][1] + 1 and p - resultado[-1][0] < maximo:
            resultado[-1] = (resultado[-1][0], p)
        else:
            resultado.append((p, p))
    return resultado


def conversor(ocr: bool, idioma: str) -> DocumentConverter:
    opciones = PdfPipelineOptions()
    opciones.do_table_structure = True
    opciones.do_ocr = ocr
    if ocr:
        opciones.ocr_options = EasyOcrOptions(lang=[idioma], force_full_page_ocr=True)
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opciones)}
    )


def convertir(ruta_pdf: Path, desde: int, hasta: int, ocr: bool, idioma: str) -> dict[int, str]:
    """Markdown de cada página del tramo. Corre en un proceso aparte (ver el llamado).

    Una conversión por página: en una conversión de varias páginas, Docling une el
    párrafo que sigue en la página siguiente y lo atribuye entero a la primera, y la
    cita tiene que dar la página donde está el texto. `traverse_pictures` exporta
    también el texto que Docling ubica dentro de una figura (un diagrama de flujo).
    """
    convertidor = conversor(ocr, idioma)
    markdown = {}
    for n in range(desde, hasta + 1):
        documento = convertidor.convert(ruta_pdf, page_range=(n, n)).document
        markdown[n] = documento.export_to_markdown(page_no=n, traverse_pictures=True)
    return markdown


def inspeccionar(pdf: pdfium.PdfDocument, doc: mf.Documento) -> tuple[list[str], list[str]]:
    """Errores (páginas imagen no declaradas) y avisos (imágenes grandes)."""
    errores: list[str] = []
    avisos: list[str] = []
    for n in doc.paginas:
        if n > len(pdf):
            errores.append(f"p. {n}: el PDF tiene {len(pdf)} páginas")
            continue
        if doc.metodo(n) == "ocr":
            continue
        pagina = pdf[n - 1]
        texto = pagina.get_textpage().get_text_range()
        if len(texto.strip()) < MIN_CARACTERES_TEXTO and n not in doc.paginas_texto_breve:
            errores.append(
                f"p. {n}: sin capa de texto ({len(texto.strip())} caracteres) y no está en paginas_ocr"
            )
            continue
        ancho, alto = pagina.get_size()
        area = ancho * alto
        for objeto in pagina.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
            izq, abajo, der, arriba = objeto.get_bounds()
            fraccion = max(0.0, der - izq) * max(0.0, arriba - abajo) / area
            if fraccion > FRACCION_IMAGEN_AVISO:
                avisos.append(f"p. {n}: imagen que cubre el {fraccion:.0%} de la página")
                break
    return errores, avisos


def extraer_documento(doc: mf.Documento, datos: Path, salida: Path, forzar: bool) -> bool:
    ruta_pdf = datos / doc.archivo
    crudo = salida / "crudo"
    destino = crudo / f"{doc.nombre}.jsonl"
    ruta_meta = crudo / f"{doc.nombre}.meta.json"
    docling = version("docling")

    if not ruta_pdf.is_file():
        print(f"[{doc.nombre}] ERROR: no está el PDF {ruta_pdf} (bajarlo de {doc.url_pdf})")
        return False
    hash_pdf = sha256(ruta_pdf)
    if hash_pdf != doc.sha256:
        print(f"[{doc.nombre}] ERROR: el SHA-256 no coincide con el manifiesto ({hash_pdf})")
        return False

    if not forzar and destino.is_file() and ruta_meta.is_file():
        meta = json.loads(ruta_meta.read_text(encoding="utf-8"))
        if (
            meta.get("formato") == FORMATO_CRUDO
            and meta.get("sha256") == hash_pdf
            and meta.get("docling") == docling
            and meta.get("paginas") == list(doc.paginas)
            and meta.get("paginas_ocr") == list(doc.paginas_ocr)
            and meta.get("paginas_figura", []) == list(doc.paginas_figura)
        ):
            print(f"[{doc.nombre}] sin cambios: se conserva el crudo (usar --forzar para rehacerlo)")
            return True

    pdf = pdfium.PdfDocument(str(ruta_pdf))
    try:
        errores, avisos = inspeccionar(pdf, doc)
        for aviso in avisos:
            print(f"[{doc.nombre}] aviso: {aviso}")
        if errores:
            for error in errores:
                print(f"[{doc.nombre}] ERROR: {error}")
            return False

        paginas_texto = [n for n in doc.paginas if doc.metodo(n) == "texto"]
        paginas_ocr = [n for n in doc.paginas if doc.metodo(n) == "ocr"]
        markdown: dict[int, str] = {}
        # Cada tanda corre en un proceso nuevo: Docling con OCR va acumulando memoria
        # de una conversión a la siguiente, y a las ~35 páginas pasa los 8 GB.
        with mp.get_context("spawn").Pool(1, maxtasksperchild=1) as pool:
            for ocr, paginas in ((False, paginas_texto), (True, paginas_ocr)):
                for desde, hasta in tramos(paginas, PAGINAS_POR_TANDA_OCR if ocr else PAGINAS_POR_TANDA):
                    print(f"[{doc.nombre}] pp. {desde}-{hasta} ({'ocr' if ocr else 'texto'})", flush=True)
                    markdown.update(pool.apply(convertir, (ruta_pdf, desde, hasta, ocr, doc.idioma)))

        revision = salida / "revision" / doc.nombre
        for n in doc.paginas:
            if not doc.requiere_correccion(n):
                continue
            revision.mkdir(parents=True, exist_ok=True)
            imagen = pdf[n - 1].render(scale=DPI_REVISION / 72).to_pil()
            imagen.save(revision / f"p{n:03d}.png")
            borrador = "ocr" if n in doc.paginas_ocr else "texto"
            (revision / f"p{n:03d}.{borrador}.md").write_text(markdown[n], encoding="utf-8")
    finally:
        pdf.close()

    crudo.mkdir(parents=True, exist_ok=True)
    with destino.open("w", encoding="utf-8") as f:
        for n in doc.paginas:
            fila = {"pagina_pdf": n, "metodo": doc.metodo(n), "markdown": markdown[n]}
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
    meta = {
        "documento": doc.nombre,
        "sha256": hash_pdf,
        "docling": docling,
        "formato": FORMATO_CRUDO,
        "fecha": date.today().isoformat(),
        "paginas": list(doc.paginas),
        "paginas_ocr": list(doc.paginas_ocr),
        "paginas_figura": list(doc.paginas_figura),
        "avisos": avisos,
    }
    ruta_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{doc.nombre}] {len(doc.paginas)} páginas ({len(paginas_ocr)} con OCR) → {destino}")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--datos", type=Path, default=mf.DATOS_POR_DEFECTO)
    parser.add_argument("--manifiesto", type=Path, default=None)
    parser.add_argument("--documento", action="append", help="clave, id o nombre; se repite")
    parser.add_argument("--forzar", action="store_true", help="rehace el crudo aunque no haya cambios")
    args = parser.parse_args(argv)

    manifiesto = mf.cargar(args.manifiesto)
    documentos = (
        [manifiesto.documento(d) for d in args.documento] if args.documento else manifiesto.documentos
    )
    salida = mf.directorio_version(args.datos, manifiesto)
    resultados = [extraer_documento(d, args.datos, salida, args.forzar) for d in documentos]
    fallidos = sum(not r for r in resultados)
    if fallidos:
        print(f"{fallidos} documento(s) con error: no se extrajeron.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
