"""Fragmentado del corpus procesado (T48; DA-55, punto 6), sobre páginas sintéticas."""

from app.rag.fragmentado import Pagina, fragmentar


def pagina(numero: int, texto: str, metodo: str = "texto", corregido: bool = False) -> Pagina:
    return Pagina(pagina_pdf=numero, metodo=metodo, corregido=corregido, texto=texto)


def oracion(n: int) -> str:
    return f"La oración número {n} recomienda comer verduras de estación todos los días."


def parrafos(cantidad: int) -> str:
    return "\n\n".join(oracion(n) for n in range(cantidad))


PAGINAS = [
    pagina(10, f"## Introducción\n\n{parrafos(30)}\n\n## Recomendaciones\n\nPrimer párrafo de la sección."),
    # Empieza a mitad de sección: sigue en "Recomendaciones", de la página anterior.
    pagina(11, f"continúa el texto de la página anterior.\n\n### Verduras\n\n{parrafos(3)}", "ocr", True),
    pagina(12, ""),  # dorso en blanco
    pagina(13, "   \n"),
    # Un encabezado al final de la página, sin texto debajo: rige en la siguiente.
    pagina(14, "Cierre de verduras.\n\n## Agua"),
    pagina(15, "Tomar 8 vasos de agua segura por día."),
]


def test_ningun_fragmento_queda_vacio():
    fragmentos = fragmentar("09", PAGINAS)
    assert fragmentos
    assert all(f.texto.strip() for f in fragmentos)


def test_cada_fragmento_conserva_documento_seccion_pagina_y_metodo():
    fragmentos = fragmentar("09", PAGINAS)
    assert {f.documento_id for f in fragmentos} == {"09"}
    por_pagina = {(f.pagina_pdf, f.seccion) for f in fragmentos}
    assert (10, "Introducción") in por_pagina
    assert (10, "Recomendaciones") in por_pagina
    ocr = [f for f in fragmentos if f.pagina_pdf == 11]
    assert ocr and all(f.metodo == "ocr" and f.corregido for f in ocr)


def test_ningun_fragmento_cruza_paginas():
    textos = {p.pagina_pdf: p.texto for p in PAGINAS}
    for fragmento in fragmentar("09", PAGINAS):
        for parrafo in fragmento.texto.split("\n\n"):
            assert parrafo in textos[fragmento.pagina_pdf]


def test_el_titulo_de_la_seccion_pasa_a_la_pagina_siguiente():
    fragmentos = fragmentar("09", PAGINAS)
    inicio_11 = next(f for f in fragmentos if f.pagina_pdf == 11)
    assert inicio_11.texto.startswith("continúa el texto")
    assert inicio_11.seccion == "Recomendaciones"
    assert {f.seccion for f in fragmentos if f.pagina_pdf == 11} == {"Recomendaciones", "Verduras"}
    # "## Agua" cierra la página 14 sin texto debajo, y rige en la 15.
    assert [f.seccion for f in fragmentos if f.pagina_pdf == 15] == ["Agua"]


def test_un_encabezado_de_nivel_mayor_descarta_los_mas_profundos():
    fragmentos = fragmentar("09", PAGINAS)
    # Después de "### Verduras" (p. 11), "## Agua" (p. 14) reemplaza a ambos.
    assert [f.seccion for f in fragmentos if f.pagina_pdf == 14] == ["Verduras"]
    assert [f.seccion for f in fragmentos if f.pagina_pdf == 15] == ["Agua"]


def test_las_paginas_sin_texto_no_dan_fragmentos():
    paginas = {f.pagina_pdf for f in fragmentar("09", PAGINAS)}
    assert 12 not in paginas
    assert 13 not in paginas


def test_los_fragmentos_respetan_el_tamano_y_se_solapan():
    fragmentos = [f for f in fragmentar("09", PAGINAS) if f.seccion == "Introducción"]
    assert len(fragmentos) > 1
    assert all(len(f.texto) <= 1200 for f in fragmentos)
    # El solapamiento repite el final de un fragmento al principio del siguiente.
    assert fragmentos[0].texto.split("\n\n")[-1] == fragmentos[1].texto.split("\n\n")[0]


def test_una_tabla_corta_queda_entera_con_su_texto():
    tabla = "| Grupo | Porción |\n|---|---|\n| Frutas | 2 a 3 |\n| Verduras | 1/2 plato |"
    fragmentos = fragmentar("12", [pagina(33, f"## Plato\n\nAlmuerzos y cenas:\n\n{tabla}\n\nUna fruta.")])
    assert len(fragmentos) == 1
    assert tabla in fragmentos[0].texto


def test_una_tabla_mas_larga_que_el_tamano_queda_entera_en_su_fragmento():
    filas = "\n".join(f"| Alimento {n} | Porción recomendada para la comida número {n} del día |" for n in range(40))
    tabla = f"| Alimento | Porción |\n|---|---|\n{filas}"
    assert len(tabla) > 1200
    largo = " ".join([oracion(1)] * 5)
    texto = f"## Porciones\n\n{largo}\n\nTabla 74. Ejemplos de cada grupo.\n\n{tabla}\n\nTexto después de la tabla."
    fragmentos = fragmentar("01", [pagina(165, texto)])
    # El párrafo corto que la precede es su título y va con ella; el largo queda aparte.
    assert [f.texto for f in fragmentos] == [
        largo,
        f"Tabla 74. Ejemplos de cada grupo.\n\n{tabla}",
        "Texto después de la tabla.",
    ]
    assert {f.seccion for f in fragmentos} == {"Porciones"}


def test_un_texto_sin_letras_ni_digitos_no_da_fragmento():
    fragmentos = fragmentar("06", [pagina(14, "## Remarks\n\n▶"), pagina(15, "▶\n\nDrink water every day.")])
    assert [f.texto for f in fragmentos] == ["▶\n\nDrink water every day."]
