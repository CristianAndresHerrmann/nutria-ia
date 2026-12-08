"""División del texto de un fragmento en oraciones numeradas (T48; DA-55, punto 2)."""

from app.rag.oraciones import dividir


def test_cada_fila_de_una_tabla_es_una_oracion_sin_la_separadora():
    texto = (
        "| LECHE, YOGUR Y QUESO | FRUTAS | CEREALES |\n"
        "|---|---|---|\n"
        "| Leche | Frescas, preferentemente de estación | Pan integral |\n"
        "| Yogur natural sin agregados | | Copos de cereal sin azúcar agregado |"
    )
    assert dividir(texto) == [
        "| LECHE, YOGUR Y QUESO | FRUTAS | CEREALES |",
        "| Leche | Frescas, preferentemente de estación | Pan integral |",
        "| Yogur natural sin agregados | | Copos de cereal sin azúcar agregado |",
    ]


def test_la_tabla_con_alineacion_tambien_saltea_la_separadora():
    assert dividir("| a | b |\n|:---|---:|\n| 1 | 2 |") == ["| a | b |", "| 1 | 2 |"]


def test_cada_item_de_una_lista_es_una_oracion():
    texto = (
        "- Realizar 4 comidas diarias: desayuno, almuerzo, merienda y cena.\n"
        "- No saltear las comidas. Tampoco picotear entre horas.\n"
        "* Elegir agua.\n"
        "1. Cocinar sin sal.\n"
        "2) Usar especias."
    )
    assert dividir(texto) == [
        "- Realizar 4 comidas diarias: desayuno, almuerzo, merienda y cena.",
        "- No saltear las comidas. Tampoco picotear entre horas.",
        "* Elegir agua.",
        "1. Cocinar sin sal.",
        "2) Usar especias.",
    ]


def test_las_lineas_de_continuacion_quedan_en_su_item():
    texto = "- La fibra soluble: enlentece\n  la absorción de la glucosa.\n- La acidez."
    assert dividir(texto) == ["- La fibra soluble: enlentece la absorción de la glucosa.", "- La acidez."]


def test_la_prosa_se_divide_en_oraciones():
    texto = "Se recomienda comer verduras. El consumo de sal debe ser bajo! ¿Y el agua? 8 vasos por día."
    assert dividir(texto) == [
        "Se recomienda comer verduras.",
        "El consumo de sal debe ser bajo!",
        "¿Y el agua?",
        "8 vasos por día.",
    ]


def test_abreviaturas_iniciales_y_decimales_no_cortan_la_oracion():
    texto = (
        "Consumir aprox. 25 g de fibra por día, p. ej. Legumbres o cereales integrales. "
        "Según la Dra. Pérez y J. Gómez, el valor es 1.5 veces mayor que en el Cap. 3 del informe."
    )
    assert dividir(texto) == [
        "Consumir aprox. 25 g de fibra por día, p. ej. Legumbres o cereales integrales.",
        "Según la Dra. Pérez y J. Gómez, el valor es 1.5 veces mayor que en el Cap. 3 del informe.",
    ]


def test_un_parrafo_que_da_pedazos_muy_cortos_queda_entero():
    texto = "Tabla 3. Recomendaciones de ingesta diaria para adultos con diabetes tipo 2."
    assert dividir(texto) == [texto]


def test_parrafos_tablas_y_listas_mezclados_conservan_el_orden():
    texto = (
        "**Almuerzos y cenas:**\n\n"
        "| ½ PLATO | ¼ PLATO |\n|---|---|\n| Verduras | Proteínas |\n\n"
        "Se puede condimentar con aceite crudo. Una fruta como postre.\n\n"
        "- Agua segura."
    )
    assert dividir(texto) == [
        "**Almuerzos y cenas:**",
        "| ½ PLATO | ¼ PLATO |",
        "| Verduras | Proteínas |",
        "Se puede condimentar con aceite crudo.",
        "Una fruta como postre.",
        "- Agua segura.",
    ]


def test_un_texto_sin_cortes_es_una_sola_oracion():
    texto = "ja evitar el puré y preferir la papa hervida y fría"
    assert dividir(texto) == [texto]


def test_nunca_queda_vacia_si_hay_texto():
    assert dividir("▶") == ["▶"]
    assert dividir("▶\n\nComer frutas.") == ["Comer frutas."]
