"""Preparación del corpus del RAG (T82): manifiesto, limpieza, correcciones y validación.

La extracción con Docling (`corpus/extraer.py`) no se testea acá: corre solo en la
etapa `corpus` del Dockerfile. Estos tests cubren la parte que no depende de ella.
"""

import json
import re

import pytest
import yaml

from corpus import manifiesto as mf
from corpus import procesar


def documento(**cambios) -> mf.Documento:
    datos = {
        "id": "99",
        "clave": "PRU",
        "titulo": "Guía de prueba",
        "organismo": "Organismo de prueba",
        "anio": 2026,
        "idioma": "es",
        "alcance": "general",
        "licencia": "CC BY 4.0",
        "url": "https://example.org",
        "url_pdf": "https://example.org/guia.pdf",
        "archivo": "guia.pdf",
        "sha256": "0" * 64,
        "paginas": [[1, 3]],
        "paginas_ocr": [2],
        "limpieza": [r"Guía de prueba · \d+"],
        "verificaciones": [],
    }
    datos.update(cambios)
    return mf._documento(datos)


def correccion(directorio, nombre, pagina, texto, **meta):
    ruta = directorio / nombre / f"p{pagina:03d}.md"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    cabecera = {"pagina_pdf": pagina, "revisado": "2026-12-07", **meta}
    ruta.write_text(f"---\n{yaml.safe_dump(cabecera)}---\n{texto}\n", encoding="utf-8")
    return ruta


def crudo(*filas):
    return {f[0]: {"pagina_pdf": f[0], "metodo": f[1], "markdown": f[2]} for f in filas}


# --- Limpieza ---------------------------------------------------------------


def test_limpiar_saca_encabezados_y_marcas_de_imagen_pero_no_filas_de_tabla():
    markdown = (
        "Guía de prueba · 12\n"
        "## Recomendaciones\n"
        "<!-- image -->\n"
        "Consumir verduras.\n"
        "\n\n\n"
        "| Guía de prueba · 12 | otra celda |"
    )
    texto = procesar.limpiar(markdown, [r"Guía de prueba · \d+"])
    assert texto == "## Recomendaciones\nConsumir verduras.\n\n| Guía de prueba · 12 | otra celda |"


def test_limpiar_decodifica_las_entidades_html_de_docling():
    assert procesar.limpiar("Frutas &amp; verduras", []) == "Frutas & verduras"


def test_limpiar_une_las_palabras_partidas_con_guion_blando():
    texto = "exclusión de cuatro ce­ reales y develop­- ment\n| fi­ la | b |"
    assert procesar.limpiar(texto, []) == "exclusión de cuatro cereales y development\n| fila | b |"


def test_limpiar_solo_saca_lineas_que_coinciden_enteras():
    texto = procesar.limpiar("Ver la Guía de prueba · 3 para más detalle.", [r"Guía de prueba · \d+"])
    assert texto == "Ver la Guía de prueba · 3 para más detalle."


TESTIMONIO = r'^\**"(?:(?!\n\**").)*?Persona de g[ée]nero[^\n]*$'


def test_excluir_bloques_saca_los_testimonios_y_deja_la_guia():
    texto = (
        "Planificar las comidas de la semana.\n"
        '"Me cuesta mi trabajo". Persona de género femenino, docente, 33 años.\n'
        "Comer despacio contribuye a la saciedad.\n"
        '**"Siento que mi cuerpo no acompaña".** Persona de género femenino, 39 años.\n'
        '"El cuerpo de talla grande es un problema para mí:\n'
        "\n"
        '- "Físicamente: disnea.\n'
        '- Todos se relacionan." Persona de género femenino, 31 años.\n'
        "Tener una jarra de agua disponible."
    )
    assert procesar.excluir_bloques(texto, [TESTIMONIO]) == (
        "Planificar las comidas de la semana.\n"
        "\n"
        "Comer despacio contribuye a la saciedad.\n"
        "\n"
        "Tener una jarra de agua disponible."
    )


def test_excluir_bloques_no_cruza_una_cita_de_la_guia_sin_atribucion():
    texto = (
        '"HTA oculta": valores normales en el consultorio.\n'
        "Texto de la guía.\n"
        '"Me cuesta mi trabajo". Persona de género femenino, 33 años.'
    )
    assert procesar.excluir_bloques(texto, [TESTIMONIO]) == (
        '"HTA oculta": valores normales en el consultorio.\nTexto de la guía.'
    )


def test_los_bloques_excluidos_tambien_se_sacan_de_una_pagina_corregida(tmp_path):
    doc = documento(bloques_excluidos=[TESTIMONIO])
    correccion(tmp_path, doc.nombre, 2, 'Pauta.\n"Testimonio". Persona de género masculino, 40 años.')
    paginas, errores = procesar.procesar_documento(
        doc,
        crudo((1, "texto", 'Uno.\n"Otro". Persona de género femenino.'), (2, "ocr", "x"), (3, "texto", "Tres")),
        tmp_path,
    )
    assert errores == []
    assert [p.texto for p in paginas] == ["Uno.", "Pauta.", "Tres"]


def test_obe_excluye_los_testimonios(corpus_v2):
    obe = next(d for d in corpus_v2.documentos if d.clave == "OBE")
    assert obe.bloques_excluidos == (TESTIMONIO,)


# --- Correcciones y validación -------------------------------------------------


def test_la_pagina_ocr_se_reemplaza_por_su_correccion(tmp_path):
    doc = documento()
    correccion(tmp_path, doc.nombre, 2, "| Grupo | Porciones |\n|---|---|\n| Frutas | 2 o 3 |")
    paginas, errores = procesar.procesar_documento(
        doc,
        crudo((1, "texto", "Uno"), (2, "ocr", "Fruta5 | 2 0 3"), (3, "texto", "Tres")),
        tmp_path,
    )
    assert errores == []
    segunda = paginas[1]
    assert (segunda.pagina_pdf, segunda.metodo, segunda.corregido) == (2, "ocr", True)
    assert "| Frutas | 2 o 3 |" in segunda.texto
    assert not paginas[0].corregido


def test_una_pagina_ocr_sin_correccion_es_un_error(tmp_path):
    doc = documento()
    paginas, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Uno"), (2, "ocr", "borrador"), (3, "texto", "Tres")), tmp_path
    )
    assert [p.pagina_pdf for p in paginas] == [1, 3]
    assert any("p. 2: página con OCR sin corrección" in e for e in errores)


def test_una_pagina_con_figuras_sin_correccion_es_un_error(tmp_path):
    doc = documento(paginas_figura=[3])
    paginas, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Uno"), (2, "ocr", "D0s"), (3, "texto", "Tres <!-- image -->")), tmp_path
    )
    assert 3 not in [p.pagina_pdf for p in paginas]
    assert any("p. 3: página con figuras sin corrección" in e for e in errores)
    correccion(tmp_path, doc.nombre, 2, "Dos")
    correccion(tmp_path, doc.nombre, 3, "Tres\n\n| Tabla | de la figura |\n|---|---|")
    paginas, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Uno"), (2, "ocr", "D0s"), (3, "texto", "Tres <!-- image -->")), tmp_path
    )
    assert errores == []
    assert (paginas[2].metodo, paginas[2].corregido) == ("texto", True)


def test_una_pagina_de_texto_tambien_se_puede_corregir(tmp_path):
    doc = documento()
    correccion(tmp_path, doc.nombre, 1, "Uno, corregido")
    correccion(tmp_path, doc.nombre, 2, "Dos")
    paginas, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Un0"), (2, "ocr", "D0s"), (3, "texto", "Tres")), tmp_path
    )
    assert errores == []
    assert (paginas[0].metodo, paginas[0].corregido, paginas[0].texto) == ("texto", True, "Uno, corregido")


def test_una_pagina_sin_texto_queda_vacia(tmp_path):
    doc = documento()
    ruta = tmp_path / doc.nombre / "p002.md"
    ruta.parent.mkdir(parents=True)
    ruta.write_text("---\npagina_pdf: 2\nrevisado: 2026-12-07\nsin_texto: true\n---\n", encoding="utf-8")
    paginas, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Uno"), (2, "ocr", "<!-- image -->"), (3, "texto", "Tres")), tmp_path
    )
    assert errores == []
    assert (paginas[1].corregido, paginas[1].texto) == (True, "")


def test_falta_una_pagina_en_el_crudo(tmp_path):
    doc = documento(paginas_ocr=[])
    _, errores = procesar.procesar_documento(doc, crudo((1, "texto", "Uno"), (3, "texto", "Tres")), tmp_path)
    assert any("p. 2: no está en el crudo" in e for e in errores)


def test_el_metodo_del_crudo_tiene_que_coincidir_con_el_manifiesto(tmp_path):
    doc = documento(paginas_ocr=[])
    _, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Uno"), (2, "ocr", "Dos"), (3, "texto", "Tres")), tmp_path
    )
    assert any("p. 2: el crudo es ocr y el manifiesto dice texto" in e for e in errores)


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [
        ("Sin front matter\n", "falta el front matter"),
        ("---\npagina_pdf: 7\nrevisado: 2026-12-07\n---\nTexto\n", "no coincide con el archivo"),
        ("---\npagina_pdf: 2\n---\nTexto\n", "falta la fecha de revisión"),
        ("---\npagina_pdf: 2\nrevisado: 2026-12-07\n---\n\n", "está vacío"),
        ("---\npagina_pdf: 2\nrevisado: 2026-12-07\nsin_texto: true\n---\nAlgo\n", "sin_texto y también texto"),
    ],
)
def test_una_correccion_mal_formada_es_un_error(tmp_path, contenido, mensaje):
    doc = documento()
    ruta = tmp_path / doc.nombre / "p002.md"
    ruta.parent.mkdir(parents=True)
    ruta.write_text(contenido, encoding="utf-8")
    _, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Uno"), (2, "ocr", "Dos"), (3, "texto", "Tres")), tmp_path
    )
    assert any(mensaje in e for e in errores)


def test_la_verificacion_compara_sin_enfasis_mayusculas_ni_saltos_de_linea(tmp_path):
    doc = documento(
        paginas_ocr=[],
        verificaciones=[{"pagina": 1, "contiene": "Realizar 4 comidas al día (desayuno, almuerzo"}],
    )
    _, errores = procesar.procesar_documento(
        doc,
        crudo(
            (1, "texto", "- **Realizar 4 comidas** al día\n(desayuno, almuerzo, merienda y cena)."),
            (2, "texto", "Dos"),
            (3, "texto", "Tres"),
        ),
        tmp_path,
    )
    assert errores == []


def test_una_pagina_citada_sin_su_fragmento_es_un_error(tmp_path):
    doc = documento(paginas_ocr=[], verificaciones=[{"pagina": 3, "contiene": "medio plato de verduras"}])
    _, errores = procesar.procesar_documento(
        doc, crudo((1, "texto", "Uno"), (2, "texto", "Dos"), (3, "texto", "Medio plat0 de verduras")), tmp_path
    )
    assert any("p. 3: no contiene 'medio plato de verduras'" in e for e in errores)


def test_algo_de_no_contiene_en_el_texto_procesado_es_un_error(tmp_path):
    """Una cantidad sacada con `bloques_excluidos` pasa; si el patrón deja de coincidir, no."""
    filas = crudo((1, "texto", "Sumar aceite.\n\nHasta 2,0 G/KG por día."), (2, "texto", "Dos"), (3, "texto", "Tres"))
    con_exclusion = documento(paginas_ocr=[], bloques_excluidos=["^Hasta .*?día\\.$"], no_contiene=["g/kg"])
    sin_exclusion = documento(paginas_ocr=[], no_contiene=["g/kg"])

    paginas, errores = procesar.procesar_documento(con_exclusion, filas, tmp_path)
    assert (errores, paginas[0].texto) == ([], "Sumar aceite.")
    _, errores = procesar.procesar_documento(sin_exclusion, filas, tmp_path)
    assert errores == ["[99-PRU] p. 1: contiene 'G/KG', que tenía que quedar afuera"]


def test_reporte_de_lineas_repetidas():
    doc = documento(paginas=[[1, 10]], paginas_ocr=[])
    paginas = [
        procesar.Pagina(n, "texto", False, f"Encabezado del documento\nPágina {n}\nTexto propio {n * 'x'}")
        for n in range(1, 11)
    ]
    repetidas = {linea: veces for veces, linea in procesar.lineas_repetidas(doc, paginas)}
    assert repetidas["Encabezado del documento"] == 10
    assert repetidas["Página 1"] == 10  # los números se comparan como #
    assert not any(linea.startswith("Texto propio") for linea in repetidas)


# --- Comando completo ----------------------------------------------------------


def preparar_datos(tmp_path, con_correccion=True):
    datos = tmp_path / "datos-rag"
    manifiesto = {
        "version": "corpus-prueba",
        "documentos": [
            {
                "id": "99",
                "clave": "PRU",
                "titulo": "Guía de prueba",
                "organismo": "Organismo de prueba",
                "anio": 2026,
                "idioma": "es",
                "alcance": "general",
                "licencia": "CC BY 4.0",
                "url": "https://example.org",
                "url_pdf": "https://example.org/guia.pdf",
                "archivo": "guia.pdf",
                "sha256": "0" * 64,
                "paginas": [[1, 2]],
                "paginas_ocr": [2],
                "limpieza": [r"Pie \d+"],
                "verificaciones": [{"pagina": 2, "contiene": "1/4 plato"}],
            }
        ],
    }
    ruta_manifiesto = tmp_path / "manifiesto.yaml"
    ruta_manifiesto.write_text(yaml.safe_dump(manifiesto, allow_unicode=True), encoding="utf-8")
    crudo_dir = datos / "corpus-prueba" / "crudo"
    crudo_dir.mkdir(parents=True)
    filas = [
        {"pagina_pdf": 1, "metodo": "texto", "markdown": "Texto de la p. 1\nPie 1"},
        {"pagina_pdf": 2, "metodo": "ocr", "markdown": "4/4 PLATO"},
    ]
    (crudo_dir / "99-PRU.jsonl").write_text(
        "".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas), encoding="utf-8"
    )
    (crudo_dir / "99-PRU.meta.json").write_text(json.dumps({"docling": "2.156.0"}), encoding="utf-8")
    if con_correccion:
        correccion(datos / "corpus-prueba" / "correcciones", "99-PRU", 2, "1/4 PLATO: carnes o huevo")
    return datos, ruta_manifiesto


def test_procesar_escribe_el_corpus_y_su_manifiesto(tmp_path):
    datos, ruta_manifiesto = preparar_datos(tmp_path)
    assert procesar.main(["--datos", str(datos), "--manifiesto", str(ruta_manifiesto)]) == 0

    procesado = datos / "corpus-prueba" / "procesado"
    filas = [
        json.loads(linea)
        for linea in (procesado / "documentos" / "99-PRU.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert filas == [
        {
            "corpus_version": "corpus-prueba",
            "document_id": "99",
            "clave": "PRU",
            "pagina_pdf": 1,
            "metodo": "texto",
            "corregido": False,
            "texto": "Texto de la p. 1",
        },
        {
            "corpus_version": "corpus-prueba",
            "document_id": "99",
            "clave": "PRU",
            "pagina_pdf": 2,
            "metodo": "ocr",
            "corregido": True,
            "texto": "1/4 PLATO: carnes o huevo",
        },
    ]
    resumen = json.loads((procesado / "manifiesto.json").read_text(encoding="utf-8"))
    assert resumen["total_paginas"] == 2
    assert resumen["paginas_por_metodo"] == {"texto": 1, "ocr": 1}
    assert resumen["docling"] == ["2.156.0"]
    assert resumen["documentos"][0]["nombre"] == "99-PRU"
    assert re.fullmatch(r"[0-9a-f]{64}", resumen["documentos"][0]["sha256_archivo"])
    assert not (datos / "corpus-prueba" / "procesado.tmp").exists()


def test_procesar_reemplaza_el_corpus_anterior(tmp_path):
    datos, ruta_manifiesto = preparar_datos(tmp_path)
    argumentos = ["--datos", str(datos), "--manifiesto", str(ruta_manifiesto)]
    assert procesar.main(argumentos) == 0
    sobrante = datos / "corpus-prueba" / "procesado" / "documentos" / "viejo.jsonl"
    sobrante.write_text("{}\n", encoding="utf-8")
    assert procesar.main(argumentos) == 0
    assert not sobrante.exists()
    assert (datos / "corpus-prueba" / "procesado" / "manifiesto.json").is_file()
    assert sorted(p.name for p in (datos / "corpus-prueba").iterdir() if p.name.startswith("procesado")) == [
        "procesado"
    ]


def test_procesar_no_escribe_nada_si_falta_una_correccion(tmp_path, capsys):
    datos, ruta_manifiesto = preparar_datos(tmp_path, con_correccion=False)
    assert procesar.main(["--datos", str(datos), "--manifiesto", str(ruta_manifiesto)]) == 1
    assert not (datos / "corpus-prueba" / "procesado").exists()
    assert "página con OCR sin corrección" in capsys.readouterr().out


# --- Manifiestos versionados del corpus v2, v3 y v4 -------------------------------


@pytest.fixture(scope="module")
def corpus_v2():
    return mf.cargar(mf.DIRECTORIO_MANIFIESTOS / "corpus-v2.yaml")


@pytest.fixture(scope="module")
def corpus_v3():
    return mf.cargar(mf.DIRECTORIO_MANIFIESTOS / "corpus-v3.yaml")


@pytest.fixture(scope="module")
def corpus_v4():
    return mf.cargar()


def test_el_vigente_es_el_v4_con_deporte_bajo_peso_en_mayores_y_lactosa(corpus_v3, corpus_v4):
    """T86 (DA-71): el v3 sin cambios más cuatro fuentes, sin cantidades ni suplementos."""
    assert mf.VERSION_VIGENTE == corpus_v4.version == "corpus-v4"
    assert corpus_v4.documentos[: len(corpus_v3.documentos)] == corpus_v3.documentos
    nuevos = corpus_v4.documentos[len(corpus_v3.documentos):]
    assert {d.nombre: d.alcance for d in nuevos} == {
        "32-DEP": "deporte", "33-FUT": "deporte", "35-BPM": "bajo_peso_mayores", "36-LACT": "lactosa",
    }
    assert all(d.no_contiene and d.verificaciones for d in nuevos)


def test_el_v3_suma_las_guias_de_poblaciones(corpus_v2, corpus_v3):
    """T79 (DA-65): el v2 sin cambios más embarazo, lactancia y personas mayores."""
    assert corpus_v3.version == "corpus-v3"
    assert corpus_v3.documentos[: len(corpus_v2.documentos)] == corpus_v2.documentos
    nuevos = {d.nombre: d.alcance for d in corpus_v3.documentos[len(corpus_v2.documentos):]}
    assert nuevos == {"17-EMB": "embarazo", "18-EMBUY": "embarazo", "18L-LAC": "lactancia", "19-PM": "personas_mayores"}
    assert corpus_v3.total_paginas == 521
    assert not any(d.paginas_ocr for d in corpus_v3.documentos if d.nombre in nuevos)


def test_los_alcances_de_la_consulta_estan_en_el_corpus(corpus_v4):
    from app.services.recuperacion.consultas import (
        ALCANCES_POR_INTOLERANCIA,
        ALCANCES_POR_OBJETIVO,
        ALCANCES_POR_OBJETIVO_Y_POBLACION,
        ALCANCES_POR_POBLACION,
    )

    tablas = (
        ALCANCES_POR_POBLACION, ALCANCES_POR_OBJETIVO, ALCANCES_POR_OBJETIVO_Y_POBLACION, ALCANCES_POR_INTOLERANCIA,
    )
    alcances = {d.alcance for d in corpus_v4.documentos}
    pedidos = {a for tabla in tablas for t in tabla.values() for a in t}
    assert pedidos <= alcances


def test_el_corpus_v2_tiene_13_documentos_y_469_paginas(corpus_v2):
    assert corpus_v2.version == "corpus-v2"
    assert len(corpus_v2.documentos) == 13
    assert corpus_v2.total_paginas == 469


def test_el_manual_entra_entero_con_ocr(corpus_v2):
    manual = corpus_v2.documento("MAN")
    assert len(manual.paginas) == 107
    assert manual.paginas_ocr == manual.paginas


def test_las_paginas_ocr_de_los_demas_documentos(corpus_v2):
    ocr = {d.clave: list(d.paginas_ocr) for d in corpus_v2.documentos if d.paginas_ocr and d.clave != "MAN"}
    assert ocr == {"GAPA": [28, 29, 30], "DM2": [244], "HTA": [7], "OBE": [29, 30, 31, 33]}


@pytest.mark.parametrize("version", ["corpus-v2", "corpus-v3", "corpus-v4"])
def test_manifiesto_coherente(version):
    corpus = mf.cargar(mf.DIRECTORIO_MANIFIESTOS / f"{version}.yaml")
    nombres = [d.nombre for d in corpus.documentos]
    assert len(set(nombres)) == len(nombres)
    for d in corpus.documentos:
        assert re.fullmatch(r"[0-9a-f]{64}", d.sha256), d.nombre
        assert set(d.paginas_ocr) <= set(d.paginas), d.nombre
        assert set(d.paginas_texto_breve) <= set(d.paginas) - set(d.paginas_ocr), d.nombre
        assert set(d.paginas_figura) <= set(d.paginas) - set(d.paginas_ocr), d.nombre
        for patron in (*d.limpieza, *d.bloques_excluidos, *d.no_contiene):
            re.compile(patron)
        for v in d.verificaciones:
            assert v.pagina in d.paginas, (d.nombre, v.pagina)
            assert v.contiene.strip(), (d.nombre, v.pagina)


def test_expandir_rangos():
    assert mf.expandir_rangos([[3, 5], 9, [4, 6]]) == (3, 4, 5, 6, 9)
    with pytest.raises(ValueError):
        mf.expandir_rangos([[5, 3]])
