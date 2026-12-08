"""Fragmentado del corpus procesado (T48; DA-55, punto 6).

Sobre el Markdown de cada página (lo que deja `corpus.procesar`, con el OCR corregido):

1. por sección, con `MarkdownHeaderTextSplitter`, página por página: ningún fragmento
   cruza páginas, así cada uno conserva la `pagina_pdf` que se cita;
2. por tamaño, con `RecursiveCharacterTextSplitter` (`TAMANO` caracteres con
   `SOLAPAMIENTO` de solapamiento).

- El título de la sección vigente pasa de una página a la siguiente: el texto que una
  página trae antes de su primer encabezado sigue en la sección de la anterior.
- Las tablas quedan enteras, en un fragmento (DA-55, punto 9). Una tabla más larga que
  `TAMANO` va en su propio fragmento, con el párrafo corto que la precede (su título).
- Un fragmento sin letras ni dígitos se descarta.
- Las páginas sin texto (dorsos en blanco) no dan fragmentos.

Los tamaños se calibran en T49.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

TAMANO = 1200
SOLAPAMIENTO = 150
NIVELES = [("#", "1"), ("##", "2"), ("###", "3"), ("####", "4")]
ENCABEZADO = re.compile(r"^\s*(#{1,4})\s+(.+?)\s*#*\s*$")
FILA_TABLA = re.compile(r"^\s*\|")
# Un párrafo corto justo antes de una tabla larga es su título ("Tabla 55. Causas de…"):
# va con la tabla, en vez de quedar solo en un fragmento.
MAX_LEYENDA = 300


@dataclass(frozen=True)
class Pagina:
    pagina_pdf: int
    metodo: str
    corregido: bool
    texto: str


@dataclass(frozen=True)
class Fragmento:
    documento_id: str
    pagina_pdf: int
    seccion: str | None
    metodo: str
    corregido: bool
    texto: str


def _combinar(vigentes: dict[str, str], nuevos: dict[str, str]) -> dict[str, str]:
    """Los encabezados vigentes después de `nuevos`: un encabezado de nivel N reemplaza
    al de su nivel y descarta los más profundos; los de nivel menor siguen."""
    if not nuevos:
        return dict(vigentes)
    tope = min(int(nivel) for nivel in nuevos)
    return {n: t for n, t in vigentes.items() if int(n) < tope} | nuevos


def _seccion(encabezados: dict[str, str]) -> str | None:
    """La sección es el encabezado más específico."""
    if not encabezados:
        return None
    return encabezados[max(encabezados, key=int)]


def _al_final_de_la_pagina(vigentes: dict[str, str], texto: str) -> dict[str, str]:
    """Los encabezados vigentes al terminar la página. Se recorren las líneas porque el
    splitter no devuelve un encabezado sin texto debajo (el último de una página cuyo
    texto sigue en la siguiente)."""
    for linea in texto.splitlines():
        coincide = ENCABEZADO.match(linea)
        if coincide:
            vigentes = _combinar(vigentes, {str(len(coincide.group(1))): coincide.group(2)})
    return vigentes


def _sacar_leyenda(prosa: list[str]) -> str | None:
    """Saca de `prosa` su último párrafo si es corto, y lo devuelve."""
    while prosa and not prosa[-1].strip():
        prosa.pop()
    inicio = len(prosa)
    while inicio > 0 and prosa[inicio - 1].strip():
        inicio -= 1
    parrafo = "\n".join(prosa[inicio:]).strip()
    if not parrafo or len(parrafo) > MAX_LEYENDA:
        return None
    del prosa[inicio:]
    return parrafo


def _bloques(texto: str, tamano: int) -> list[tuple[bool, str]]:
    """Separa las tablas más largas que `tamano`: `(es_tabla_larga, texto)` en orden."""
    bloques: list[tuple[bool, str]] = []
    prosa: list[str] = []
    tabla: list[str] = []

    def cerrar_tabla() -> None:
        if not tabla:
            return
        contenido = "\n".join(tabla)
        if len(contenido) > tamano:
            leyenda = _sacar_leyenda(prosa)
            if leyenda:
                contenido = f"{leyenda}\n\n{contenido}"
            if "".join(prosa).strip():
                bloques.append((False, "\n".join(prosa)))
            prosa.clear()
            bloques.append((True, contenido))
        else:
            prosa.extend(tabla)
        tabla.clear()

    for linea in texto.split("\n"):
        if FILA_TABLA.match(linea):
            tabla.append(linea)
        else:
            cerrar_tabla()
            prosa.append(linea)
    cerrar_tabla()
    if prosa:
        bloques.append((False, "\n".join(prosa)))
    return bloques


def fragmentar(
    documento_id: str,
    paginas: Iterable[Pagina],
    tamano: int = TAMANO,
    solapamiento: int = SOLAPAMIENTO,
) -> list[Fragmento]:
    por_seccion = MarkdownHeaderTextSplitter(headers_to_split_on=NIVELES, strip_headers=True)
    por_tamano = RecursiveCharacterTextSplitter(chunk_size=tamano, chunk_overlap=solapamiento)
    vigentes: dict[str, str] = {}
    fragmentos: list[Fragmento] = []
    for pagina in paginas:
        if not pagina.texto.strip():
            continue
        for seccion in por_seccion.split_text(pagina.texto):
            encabezados = _combinar(vigentes, seccion.metadata)
            # El splitter saca las líneas en blanco y une los bloques con "  \n"; como
            # antes recorta cada línea, ese "  \n" solo puede ser suyo: se vuelve a
            # separar en párrafos para el corte por tamaño y la cita.
            contenido = seccion.page_content.replace("  \n", "\n\n")
            for es_tabla_larga, bloque in _bloques(contenido, tamano):
                pedazos = [bloque] if es_tabla_larga else por_tamano.split_text(bloque)
                fragmentos.extend(
                    Fragmento(
                        documento_id=documento_id,
                        pagina_pdf=pagina.pagina_pdf,
                        seccion=_seccion(encabezados),
                        metodo=pagina.metodo,
                        corregido=pagina.corregido,
                        texto=pedazo.strip(),
                    )
                    for pedazo in pedazos
                    # Sin letras ni dígitos (un "▶" suelto) no hay nada que citar.
                    if any(c.isalnum() for c in pedazo)
                )
        vigentes = _al_final_de_la_pagina(vigentes, pagina.texto)
    return fragmentos
