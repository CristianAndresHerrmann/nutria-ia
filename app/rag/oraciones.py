"""División del texto de un fragmento en oraciones numeradas (T48; DA-55, puntos 2 y 6).

La división se hace en la ingesta y se guarda con el fragmento (`fragmento.oraciones`),
así el prompt y lo que ve el profesional usan las mismas oraciones: la posición en la
lista es el número (`F3.1`, `F3.2`…).

- Cada fila de una tabla es una oración; la fila separadora (`|---|`) no.
- Cada ítem de una lista es una oración, con sus líneas de continuación.
- La prosa se corta en `.`, `!`, `?` o `…` seguidos de espacio y de algo que abre una
  oración (mayúscula, dígito, `¿`, `¡`), salvo después de una abreviatura o una inicial.
- Si un párrafo da pedazos demasiado cortos para ser oraciones, el párrafo queda entero.
  Si el fragmento no da ninguna oración, queda como una sola.
"""

from __future__ import annotations

import re

FILA_TABLA = re.compile(r"^\s*\|")
SEPARADOR_TABLA = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
ITEM_LISTA = re.compile(r"^\s*(?:[-*+•▶►■●]|\d{1,3}[.)]|[a-zA-Z][.)])\s+\S")
ENCABEZADO = re.compile(r"^\s*#{1,6}\s+\S")
# Fin de oración candidato: el signo, cierres opcionales, espacio, y una apertura.
FIN = re.compile(r"[.!?…][\"'»”’)\]]*\s+(?=[\"'«“‘(\[¿¡]?[A-ZÁÉÍÓÚÜÑ0-9])")
PALABRA_FINAL = re.compile(r"(\S+)$")
# Abreviaturas (sin el punto final, en minúsculas) después de las cuales un punto no
# cierra la oración. Las iniciales (una letra) se tratan aparte.
ABREVIATURAS = frozenset(
    [
        "al", "aprox", "approx", "art", "cap", "cf", "dr", "dra", "dres", "e.g", "ed", "eds",
        "ej", "fig", "figs", "i.e", "lic", "máx", "max", "mín", "min", "mr", "mrs", "nº", "nro",
        "núm", "num", "pág", "pag", "pp", "prof", "sr", "sra", "sres", "srta", "tab", "vol",
        "vols", "vs",
    ]
)
MIN_PALABRAS = 3


def _es_abreviatura(previo: str) -> bool:
    coincide = PALABRA_FINAL.search(previo)
    if not coincide:
        return False
    palabra = coincide.group(1).lower().rstrip(".").lstrip("(«\"'“")
    if len(palabra) == 1 and palabra.isalpha():
        return True
    return palabra in ABREVIATURAS or palabra.endswith(("p.ej", "e.g", "i.e"))


def _prosa(parrafo: str) -> list[str]:
    piezas: list[str] = []
    inicio = 0
    for fin in FIN.finditer(parrafo):
        corte = fin.start() + 1
        if _es_abreviatura(parrafo[inicio:corte]):
            continue
        piezas.append(parrafo[inicio : fin.end()].strip())
        inicio = fin.end()
    piezas.append(parrafo[inicio:].strip())
    piezas = [p for p in piezas if p]
    # Sin confianza: un pedazo de una o dos palabras no es una oración ("Tabla 3.",
    # una sigla suelta). El párrafo queda entero.
    if len(piezas) > 1 and any(len(p.split()) < MIN_PALABRAS for p in piezas):
        return [parrafo.strip()]
    return piezas


def _tiene_contenido(oracion: str) -> bool:
    return any(c.isalnum() for c in oracion)


def dividir(texto: str) -> list[str]:
    """Las oraciones del texto, en orden. Nunca vacía si el texto tiene contenido."""
    oraciones: list[str] = []
    parrafo: list[str] = []
    item: list[str] = []

    def cerrar_parrafo() -> None:
        if parrafo:
            oraciones.extend(_prosa(" ".join(parrafo)))
            parrafo.clear()

    def cerrar_item() -> None:
        if item:
            oraciones.append(" ".join(item))
            item.clear()

    for linea in texto.splitlines():
        limpia = linea.strip()
        if not limpia:
            cerrar_parrafo()
            cerrar_item()
        elif FILA_TABLA.match(linea):
            cerrar_parrafo()
            cerrar_item()
            if not SEPARADOR_TABLA.match(linea):
                oraciones.append(limpia)
        elif ITEM_LISTA.match(linea):
            cerrar_parrafo()
            cerrar_item()
            item.append(limpia)
        elif ENCABEZADO.match(linea):
            cerrar_parrafo()
            cerrar_item()
            oraciones.append(limpia)
        elif item:
            # Continuación del ítem: en Markdown, una línea sin línea en blanco antes
            # sigue siendo parte del ítem.
            item.append(limpia)
        else:
            parrafo.append(limpia)
    cerrar_parrafo()
    cerrar_item()

    oraciones = [o for o in oraciones if _tiene_contenido(o)]
    if not oraciones and texto.strip():
        return [texto.strip()]
    return oraciones
