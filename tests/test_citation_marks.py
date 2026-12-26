import pytest

from app.providers.fake import simulated_proposal
from app.schemas.plan_proposal import (
    PLAN_PROPOSAL_REQUEST_EXAMPLE,
    PlanProposal,
    PlanProposalRequest,
)
from app.services.citation_marks import (
    TEXT_FIELDS,
    strip_citation_marks,
    without_citation_marks,
)


# Las marcas que dejó el modelo en las corridas de T51 (v10 y v11 con RAG).
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("ayuda al control de la glucemia. [1]", "ayuda al control de la glucemia.", id="numero"),
        pytest.param("bajo índice glucémico. [1, 2]", "bajo índice glucémico.", id="numeros"),
        pytest.param("en una sola. [2] Para disminuir", "en una sola. Para disminuir", id="numero-en-el-medio"),
        pytest.param("el riesgo de hipoglucemias [25].", "el riesgo de hipoglucemias.", id="numero-antes-del-punto"),
        pytest.param("eventos cardiovasculares. 【citation】", "eventos cardiovasculares.", id="ancho-completo"),
        pytest.param(
            "con cáscara.\ue200cite\ue202turn0search0\ue201", "con cáscara.", id="token-del-proveedor"
        ),
        pytest.param("eventos cardiovasculares. [citation removed]", "eventos cardiovasculares.", id="nota-en-ingles"),
        pytest.param("de sodio. [Not allowed citation mark]", "de sodio.", id="nota-de-la-regla"),
        pytest.param(
            "índice glucémico. [No va texto de citas dentro del texto]", "índice glucémico.", id="nota-en-espanol"
        ),
        pytest.param(
            "cardiovasculares. [No corresponde incluir citas entre corchetes; se citan en el campo citations.]",
            "cardiovasculares.",
            id="nota-larga",
        ),
        pytest.param(
            "según la guía [F2]. Elegí (F2.1) integrales.", "según la guía. Elegí integrales.", id="codigo-de-fragmento"
        ),
        pytest.param("[citation] Elegí lácteos descremados.", "Elegí lácteos descremados.", id="al-principio"),
    ],
)
def test_quita_las_marcas_de_cita(text, expected):
    assert strip_citation_marks(text) == expected


# Notas y restos que pasaban la limpieza de T51, tal como los escribió el modelo en las
# mediciones y las respuestas guardadas (T96).
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("contás con heladera y microondas. [sic]", "contás con heladera y microondas.", id="sic"),
        pytest.param("y no saltearlas. [Oops]", "y no saltearlas.", id="oops"),
        pytest.param("hidratos de carbono. [no]", "hidratos de carbono.", id="no"),
        pytest.param("control de la hipertensión. [REMOVE]", "control de la hipertensión.", id="remove"),
        pytest.param("merienda y cena. [Not allowed?]", "merienda y cena.", id="not-allowed"),
        pytest.param("merienda [sic]. Elegí agua.", "merienda. Elegí agua.", id="nota-antes-del-punto"),
        pytest.param("merienda. [sic] Elegí agua.", "merienda. Elegí agua.", id="nota-en-el-medio"),
        pytest.param(
            "cereales integrales. [No incluir esta marca en el texto final]", "cereales integrales.", id="esta-marca"
        ),
        pytest.param(
            "bebida principal.〔No incluir esta marca en texto final〕", "bebida principal.", id="corchete-de-tortuga"
        ),
        pytest.param("el salero en la mesa.〔〕", "el salero en la mesa.", id="corchete-vacio"),
        pytest.param("algún lácteo y fruta. [[citation]]", "algún lácteo y fruta.", id="corchete-doble"),
        pytest.param(
            "para la hipertensión. (No debe incluir citas textuales aquí.)", "para la hipertensión.", id="parentesis"
        ),
        pytest.param("con proteína. [F4.4–F4.5; F7.4–F7.5]", "con proteína.", id="rango-de-codigos"),
        pytest.param("en microondas. (F4.4-5; F1.3-5; F2.3)", "en microondas.", id="rango-abreviado"),
        pytest.param(
            "carnes o huevo. (F1; oraciones 4 y 5). En desayunos",
            "carnes o huevo. En desayunos",
            id="codigo-con-oraciones",
        ),
        pytest.param("carnes o huevo (F1.3–F1.5); las legumbres", "carnes o huevo; las legumbres", id="codigo-interno"),
        pytest.param("y bebida de soja. F1.2 y F1.3", "y bebida de soja.", id="codigos-sueltos"),
        pytest.param("e incluí agua. F3.3 Para los días", "e incluí agua. Para los días", id="codigo-suelto-en-el-medio"),
        pytest.param(
            "cuando sea posible. F5.3, F5.4 y F5.5 respaldan estas elecciones.",
            "cuando sea posible.",
            id="oracion-de-respaldo",
        ),
        pytest.param("o cereales integrales. Citations pertinentes.", "o cereales integrales.", id="resto-en-ingles"),
        pytest.param(
            "e incluir huevo. F1.5: incluí frutas; F1.6: reducí la sal",
            "e incluir huevo. incluí frutas; reducí la sal",
            id="codigo-como-etiqueta",
        ),
    ],
)
def test_quita_las_notas_y_los_restos_conocidos(text, expected):
    assert strip_citation_marks(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("Elegí cereales integrales (arroz, avena) y legumbres.", id="parentesis"),
        pytest.param("[La regularidad en las comidas puede ayudar.]", id="oracion-entre-corchetes"),
        pytest.param("Podés solicitar [opcional] una porción más.", id="corchete-que-no-es-cita"),
        pytest.param("[La reducción de sodio contribuye al control de la hipertensión.]", id="recomendacion"),
        pytest.param("[No se incluyen marcas ni productos específicos.]", id="marcas-comerciales"),
        pytest.param("[No compres esta marca si tiene gluten]", id="esta-marca-comercial"),
        pytest.param("[no saltees comidas]", id="empieza-como-una-nota-breve"),
        pytest.param("Sumá lentejas [fuente de hierro].", id="fuente-de-un-nutriente"),
        pytest.param("Comé algo liviano (antes de tus citas médicas).", id="citas-medicas"),
        pytest.param("Priorizá el calcio; F4.1 respalda prestar atención a la vitamina D.", id="codigo-con-contenido"),
        pytest.param("Tomá 2 litros de agua por día.", id="numero-sin-corchetes"),
    ],
)
def test_deja_el_texto_que_no_es_una_marca(text):
    assert strip_citation_marks(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("Tratà de sostener tus horarios.", "Tratá de sostener tus horarios.", id="mayuscula"),
        pytest.param("Comé con calma y tratà de variar. [sic]", "Comé con calma y tratá de variar.", id="con-nota"),
        pytest.param("Un almuerzo a la carta, o à la carte.", "Un almuerzo a la carta, o à la carte.", id="otra-palabra"),
    ],
)
def test_corrige_la_tilde_de_trata(text, expected):
    assert strip_citation_marks(text) == expected


def test_conserva_los_saltos_de_linea_y_la_sangria():
    text = "Recomendaciones:\n  - Elegí integrales. [1]\n  - Sumá legumbres.\n[citation]\nCociná al vapor."

    assert strip_citation_marks(text) == "Recomendaciones:\n  - Elegí integrales.\n  - Sumá legumbres.\nCociná al vapor."


def proposal(**texts):
    data = simulated_proposal(PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE))
    data.update(texts)
    return PlanProposal.model_validate(data)


def test_limpia_los_seis_textos_de_la_propuesta():
    original = proposal(**{field: f"Texto de {field}. [1]" for field in TEXT_FIELDS})

    cleaned, violations = without_citation_marks(original)

    assert violations == []
    for field in TEXT_FIELDS:
        assert getattr(cleaned, field) == f"Texto de {field}."
    assert cleaned.meals == original.meals
    assert cleaned.citations == original.citations


def test_corrige_la_tilde_en_las_comidas_y_deja_igual_lo_demas():
    original = proposal()
    meal = original.meals[0]
    option = meal.options[0].model_copy(update={"description": "Tratà de sumar fruta"})
    wrong = meal.model_copy(
        update={"instructions": "Tratà de mantener un horario regular.", "options": [option, *meal.options[1:]]}
    )

    cleaned, violations = without_citation_marks(original.model_copy(update={"meals": [wrong, *original.meals[1:]]}))

    assert violations == []
    assert cleaned.meals[0].instructions == "Tratá de mantener un horario regular."
    assert cleaned.meals[0].options[0].description == "Tratá de sumar fruta"
    assert cleaned.meals[0].options[0].items == meal.options[0].items
    assert cleaned.meals[0].options[1:] == meal.options[1:]
    assert cleaned.meals[1:] == original.meals[1:]


def test_un_texto_que_solo_tenia_marcas_es_una_salida_invalida():
    _, violations = without_citation_marks(proposal(contextual_recommendations="[citation omitted]"))

    assert [(violation.loc, violation.msg) for violation in violations] == [
        (["contextual_recommendations"], "Texto vacío después de quitar las marcas y notas del modelo")
    ]
