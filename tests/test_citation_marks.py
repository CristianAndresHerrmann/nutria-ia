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


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("Elegí cereales integrales (arroz, avena) y legumbres.", id="parentesis"),
        pytest.param("[La regularidad en las comidas puede ayudar.]", id="oracion-entre-corchetes"),
        pytest.param("Podés solicitar [opcional] una porción más.", id="corchete-que-no-es-cita"),
        pytest.param("Tomá 2 litros de agua por día.", id="numero-sin-corchetes"),
    ],
)
def test_deja_el_texto_que_no_es_una_marca(text):
    assert strip_citation_marks(text) == text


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


def test_un_texto_que_solo_tenia_marcas_es_una_salida_invalida():
    _, violations = without_citation_marks(proposal(contextual_recommendations="[citation omitted]"))

    assert [(violation.loc, violation.msg) for violation in violations] == [
        (["contextual_recommendations"], "Texto vacío después de quitar las marcas de cita")
    ]
