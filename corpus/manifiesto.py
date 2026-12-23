"""Lectura del manifiesto del corpus (`corpus/<version>.yaml`).

El manifiesto sale del inventario de `docs/corpus-rag.md` (repo raíz): documentos,
páginas incluidas (`pagina_pdf`), páginas con OCR, patrones de limpieza y las
páginas citadas que se verifican. Sin dependencias de Docling.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DIRECTORIO_MANIFIESTOS = Path(__file__).parent
VERSION_VIGENTE = "corpus-v4"
DATOS_POR_DEFECTO = Path(os.environ.get("CORPUS_DATOS", "/datos-rag"))


@dataclass(frozen=True)
class Verificacion:
    pagina: int
    contiene: str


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
    archivo: str
    sha256: str
    paginas: tuple[int, ...]
    paginas_ocr: tuple[int, ...]
    paginas_texto_breve: tuple[int, ...] = ()
    # Páginas de texto con una figura que tiene texto fuera de la capa de texto (una
    # tabla pegada como imagen): como las de OCR, entran solo con su corrección.
    paginas_figura: tuple[int, ...] = ()
    limpieza: tuple[str, ...] = ()
    # Expresiones regulares de bloques de varias líneas que no son contenido de la guía
    # (los testimonios de pacientes de OBE). Se aplican a la página ya corregida.
    bloques_excluidos: tuple[str, ...] = ()
    # Expresiones regulares que ninguna página ya procesada puede tener (cantidades,
    # suplementos): un bloque excluido que deja de coincidir no pasa en silencio.
    no_contiene: tuple[str, ...] = ()
    verificaciones: tuple[Verificacion, ...] = field(default_factory=tuple)

    @property
    def nombre(self) -> str:
        """Nombre de archivo del documento: `02-MAN`, o solo el id si no tiene clave."""
        return f"{self.id}-{self.clave}" if self.clave else self.id

    def metodo(self, pagina: int) -> str:
        return "ocr" if pagina in self.paginas_ocr else "texto"

    def requiere_correccion(self, pagina: int) -> bool:
        return pagina in self.paginas_ocr or pagina in self.paginas_figura

    def metadatos(self) -> dict:
        return {
            "document_id": self.id,
            "clave": self.clave,
            "titulo": self.titulo,
            "organismo": self.organismo,
            "anio": self.anio,
            "idioma": self.idioma,
            "alcance": self.alcance,
            "licencia": self.licencia,
            "url": self.url,
            "url_pdf": self.url_pdf,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class Manifiesto:
    version: str
    documentos: tuple[Documento, ...]

    @property
    def total_paginas(self) -> int:
        return sum(len(d.paginas) for d in self.documentos)

    def documento(self, nombre_o_clave: str) -> Documento:
        for d in self.documentos:
            if nombre_o_clave in (d.nombre, d.clave, d.id):
                return d
        raise KeyError(f"El manifiesto no tiene el documento {nombre_o_clave!r}")


def expandir_rangos(rangos: list) -> tuple[int, ...]:
    """`[[25, 30], 99, [101, 102]]` → páginas ordenadas y sin repetir."""
    paginas: set[int] = set()
    for rango in rangos:
        if isinstance(rango, int):
            paginas.add(rango)
            continue
        desde, hasta = rango
        if desde > hasta:
            raise ValueError(f"Rango invertido: {rango}")
        paginas.update(range(desde, hasta + 1))
    return tuple(sorted(paginas))


def _documento(datos: dict) -> Documento:
    paginas = expandir_rangos(datos["paginas"])
    ocr = datos.get("paginas_ocr", [])
    paginas_ocr = paginas if ocr == "todas" else expandir_rangos(ocr)
    return Documento(
        id=str(datos["id"]),
        clave=datos.get("clave"),
        titulo=datos["titulo"],
        organismo=datos["organismo"],
        anio=int(datos["anio"]),
        idioma=datos["idioma"],
        alcance=datos["alcance"],
        licencia=datos["licencia"],
        url=datos["url"],
        url_pdf=datos["url_pdf"],
        archivo=datos["archivo"],
        sha256=datos["sha256"],
        paginas=paginas,
        paginas_ocr=paginas_ocr,
        paginas_texto_breve=expandir_rangos(datos.get("paginas_texto_breve", [])),
        paginas_figura=expandir_rangos(datos.get("paginas_figura", [])),
        limpieza=tuple(datos.get("limpieza", [])),
        bloques_excluidos=tuple(datos.get("bloques_excluidos", [])),
        no_contiene=tuple(datos.get("no_contiene", [])),
        verificaciones=tuple(
            Verificacion(pagina=int(v["pagina"]), contiene=v.get("contiene", ""))
            for v in datos.get("verificaciones", [])
        ),
    )


def cargar(ruta: Path | None = None) -> Manifiesto:
    ruta = ruta or DIRECTORIO_MANIFIESTOS / f"{VERSION_VIGENTE}.yaml"
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    return Manifiesto(
        version=datos["version"],
        documentos=tuple(_documento(d) for d in datos["documentos"]),
    )


def directorio_version(datos: Path, manifiesto: Manifiesto) -> Path:
    """`datos-rag/<version>/`: crudo, revisión, correcciones y procesado."""
    return datos / manifiesto.version
