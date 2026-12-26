import asyncio
import copy
import json

import pytest
from conftest import AlmacenFalso, EmbeddingsFalsos, recuperador_falso, usar_recuperador
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from app.providers import get_provider
from app.providers.base import ProviderOutput
from app.providers.fake import FakeProvider, simulated_proposal
from app.schemas.plan_proposal import PLAN_PROPOSAL_REQUEST_EXAMPLE, PlanProposalRequest

client = TestClient(app)


class StubProvider:
    """Devuelve un texto fijo, para simular respuestas mal formadas del proveedor."""

    name = "stub"
    model = "stub-model"

    def __init__(self, text: str, delay_seconds: float = 0):
        self.text = text
        self.delay_seconds = delay_seconds
        self.calls = 0
        self.prompts = []

    async def generate(self, prompt, request, fragments=()):
        self.calls += 1
        self.prompts.append(prompt)
        await asyncio.sleep(self.delay_seconds)
        return ProviderOutput(text=self.text, input_tokens=10, output_tokens=20)


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def use_provider(provider):
    app.dependency_overrides[get_provider] = lambda: provider
    return provider


def payload():
    return copy.deepcopy(PLAN_PROPOSAL_REQUEST_EXAMPLE)


def valid_proposal():
    return simulated_proposal(PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE))


def post(body):
    return client.post("/plan-proposals", json=body)


# --- Solicitud válida -----------------------------------------------------------


def test_solicitud_valida_devuelve_propuesta_que_cumple_el_contrato():
    use_provider(FakeProvider())

    response = post(payload())

    assert response.status_code == 200
    body = response.json()
    proposal = body["proposal"]
    assert [meal["meal_type"] for meal in proposal["meals"]] == PLAN_PROPOSAL_REQUEST_EXAMPLE["meal_types"]
    assert "clinical_recommendations" not in proposal
    for field in ("situational_diagnosis", "introduction", "objectives", "general_recommendations",
                  "contextual_recommendations", "thematic_recommendations"):
        assert proposal[field]

    catalog = PLAN_PROPOSAL_REQUEST_EXAMPLE["catalog"]
    known = {
        "food": {food["code"] for food in catalog["foods"]},
        "food_group": {group["code"] for group in catalog["food_groups"]},
        "recipe": {recipe["code"] for recipe in PLAN_PROPOSAL_REQUEST_EXAMPLE["candidate_recipes"]},
    }
    items = [item for meal in proposal["meals"] for option in meal["options"] for item in option["items"]]
    assert {item["type"] for item in items} == {"food", "food_group", "recipe", "free_text"}
    for item in items:
        if item["type"] != "free_text":
            assert item["code"] in known[item["type"]]


def test_la_respuesta_informa_la_version_de_plantilla_y_los_datos_de_la_generacion():
    use_provider(FakeProvider())

    generation = post(payload()).json()["generation"]

    assert generation["template_version"] == "plan_proposal_v17"
    assert generation["provider"] == "fake"
    assert generation["model"] == "fake-deterministic"
    assert generation["duration_ms"] >= 0
    assert json.loads(generation["raw_response"])["meals"]


def test_la_traza_registra_la_plantilla_elegida_por_configuracion():
    use_provider(FakeProvider())
    app.dependency_overrides[get_settings] = lambda: Settings(
        ai_provider="fake", provider_timeout_seconds=5, fake_provider_scenario="ok", plan_template="plan_proposal_v2"
    )

    generation = post(payload()).json()["generation"]

    assert generation["template_version"] == "plan_proposal_v2"


def test_solicitud_minima_tambien_genera_propuesta_valida():
    use_provider(FakeProvider())
    body = {
        "meal_types": ["dinner"],
        "catalog": {"food_groups": [{"code": "G1", "name": "Frutas"}],
                    "foods": [{"code": "A1", "name": "Manzana", "group_code": "G1"}]},
    }

    response = post(body)

    assert response.status_code == 200
    assert [meal["meal_type"] for meal in response.json()["proposal"]["meals"]] == ["dinner"]


def test_el_objetivo_es_opcional_y_llega_al_proveedor():
    provider = use_provider(StubProvider(json.dumps(valid_proposal())))
    with_goal = payload()
    with_goal["goal"] = "Controlar glucemia"
    without_goal = payload()
    without_goal.pop("goal", None)

    assert post(with_goal).status_code == 200
    assert '"goal": "Controlar glucemia"' in provider.prompts[-1]
    assert post(without_goal).status_code == 200
    assert '"goal": null' in provider.prompts[-1]


def test_catalogo_con_alimento_complementario_es_valido():
    use_provider(FakeProvider())
    body = {
        "meal_types": ["dinner"],
        "catalog": {"food_groups": [{"code": "G1", "name": "Sal, especias y hierbas"}],
                    "foods": [{"code": "A1", "name": "Sal fina", "group_code": "G1",
                               "categories": ["complementary"]}]},
    }

    assert post(body).status_code == 200


def test_un_alimento_sin_grupo_es_valido():
    # El backend no ofrece un grupo que contiene algo excluido para el paciente
    # (DA-40): sus alimentos aptos viajan sin group_code.
    use_provider(FakeProvider())
    body = {
        "meal_types": ["lunch"],
        "catalog": {"food_groups": [{"code": "G1", "name": "Verduras"}],
                    "foods": [{"code": "A1", "name": "Arroz blanco", "categories": ["carbohydrate"]},
                              {"code": "A2", "name": "Zanahoria", "group_code": "G1"}]},
    }

    assert post(body).status_code == 200


def test_composicion_esperada_e_ingredientes_son_opcionales_y_llegan_al_proveedor():
    # T60: el backend que todavía no los envía sigue funcionando.
    provider = use_provider(StubProvider(json.dumps(valid_proposal())))
    full = payload()
    bare = payload()
    bare.pop("expected_composition")
    bare["candidate_recipes"][0].pop("ingredients")

    assert post(full).status_code == 200
    assert '"expected_composition": {' in provider.prompts[-1]
    assert '"ingredients": [' in provider.prompts[-1]
    assert post(bare).status_code == 200


# --- Entrada fuera del contrato: 422 sin llamar al proveedor (RNF-07) ------------


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda body: body.update(patient_name="Paciente Ficticio"), id="campo-extra-en-la-raiz"),
        pytest.param(lambda body: body["conditions"][0].update(observations="Ver con Dra. X"), id="observaciones"),
        pytest.param(lambda body: body["habits"].update(email="ficticio@example.com"), id="campo-extra-anidado"),
        pytest.param(lambda body: body["catalog"]["foods"][0].update(id="uuid"), id="campo-extra-en-catalogo"),
        pytest.param(lambda body: body.update(meal_types=["brunch"]), id="tipo-de-comida-desconocido"),
        pytest.param(lambda body: body.update(meal_types=["lunch", "lunch"]), id="tipo-de-comida-repetido"),
        pytest.param(lambda body: body["catalog"]["foods"][1].update(code="A1"), id="codigo-repetido"),
        pytest.param(lambda body: body["catalog"]["foods"][0].update(group_code="G99"), id="grupo-inexistente"),
        pytest.param(lambda body: body["catalog"].update(foods=[]), id="catalogo-vacio"),
        pytest.param(lambda body: body["catalog"]["foods"][0].update(code="A 1"), id="codigo-con-espacio"),
        pytest.param(lambda body: body.update(goal="   "), id="objetivo-vacio"),
        pytest.param(lambda body: body.update(goal="x" * 501), id="objetivo-demasiado-largo"),
        pytest.param(lambda body: body.update(goal_categories=["bajar"]), id="categoria-de-objetivo-desconocida"),
        pytest.param(lambda body: body.update(goal_categories=["other", "other"]), id="categoria-de-objetivo-repetida"),
        pytest.param(lambda body: body.update(goal_category="other"), id="categoria-de-objetivo-unica-vieja"),
        pytest.param(lambda body: body.update(population=["adult"]), id="poblacion-desconocida"),
        pytest.param(lambda body: body.update(population=["pregnancy", "pregnancy"]), id="poblacion-repetida"),
        pytest.param(lambda body: body.update(population=["2026-08-01"]), id="poblacion-con-fecha"),
        pytest.param(lambda body: body["cooking"].update(minutes_per_day=0), id="minutos-por-dia-cero"),
        pytest.param(lambda body: body["cooking"].update(minutes_per_day=1441), id="minutos-por-dia-de-mas"),
        pytest.param(lambda body: body["cooking"].update(has_grill=True), id="equipo-no-declarado"),
        pytest.param(lambda body: body["candidate_recipes"][0].update(ingredients=["A99"]),
                     id="ingrediente-fuera-del-catalogo"),
        pytest.param(lambda body: body["expected_composition"].update(brunch=["protein"]),
                     id="composicion-de-comida-desconocida"),
        pytest.param(lambda body: body["expected_composition"].update(lunch=["calcium"]),
                     id="composicion-con-categoria-desconocida"),
    ],
)
def test_solicitud_fuera_del_contrato_da_422_y_no_llega_al_proveedor(mutate):
    provider = use_provider(StubProvider(json.dumps(valid_proposal())))
    body = payload()
    mutate(body)

    response = post(body)

    assert response.status_code == 422
    assert provider.calls == 0


# --- Salida inválida del proveedor: error controlado -----------------------------


def mutated_proposal(mutate):
    proposal = valid_proposal()
    mutate(proposal)
    return json.dumps(proposal)


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param('{"situational_diagnosis": "texto", ', id="json-roto"),
        pytest.param("Acá tenés tu plan: ...", id="texto-libre"),
        pytest.param(mutated_proposal(lambda p: p["meals"][0]["options"][0]["items"][0].update(grams=100)),
                     id="cantidad-en-gramos"),
        pytest.param(mutated_proposal(lambda p: p.update(clinical_recommendations="texto")),
                     id="recomendaciones-clinicas"),
        pytest.param(mutated_proposal(lambda p: p.pop("introduction")), id="campo-faltante"),
        pytest.param(mutated_proposal(lambda p: p["meals"][0].update(options="una opción")), id="tipo-incorrecto"),
        pytest.param(mutated_proposal(lambda p: p["meals"][0]["options"][0].update(items=[])), id="opcion-vacia"),
        pytest.param(mutated_proposal(lambda p: p["meals"][0]["options"][0]["items"].append({"type": "unknown"})),
                     id="tipo-de-item-desconocido"),
        pytest.param(mutated_proposal(lambda p: p["meals"][0]["options"][0]["items"].append(
            {"type": "free_text", "text": ""})), id="texto-libre-vacio"),
    ],
)
def test_salida_que_no_respeta_el_esquema_da_error_controlado(raw):
    use_provider(StubProvider(raw))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "INVALID_PROVIDER_OUTPUT"
    assert error["details"]["errors"]
    assert error["details"]["generation"]["raw_response"] == raw
    assert error["details"]["generation"]["template_version"] == "plan_proposal_v17"


def set_item(proposal, item):
    proposal["meals"][0]["options"][0]["items"][0] = item


@pytest.mark.parametrize(
    ("mutate", "loc"),
    [
        pytest.param(lambda p: set_item(p, {"type": "food", "code": "A99"}),
                     ["meals", 0, "options", 0, "items", 0, "code"], id="alimento-inventado"),
        pytest.param(lambda p: set_item(p, {"type": "food", "code": "G1"}),
                     ["meals", 0, "options", 0, "items", 0, "code"], id="codigo-de-otro-tipo"),
        pytest.param(lambda p: set_item(p, {"type": "recipe", "code": "R9"}),
                     ["meals", 0, "options", 0, "items", 0, "code"], id="receta-no-candidata"),
        pytest.param(lambda p: p["meals"].pop(), ["meals"], id="falta-un-tipo-de-comida"),
        pytest.param(lambda p: p["meals"][1].update(meal_type="breakfast"), ["meals", 1, "meal_type"],
                     id="tipo-de-comida-repetido"),
    ],
)
def test_salida_que_no_corresponde_a_la_solicitud_da_error_controlado(mutate, loc):
    use_provider(StubProvider(mutated_proposal(mutate)))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "INVALID_PROVIDER_OUTPUT"
    assert loc in [violation["loc"] for violation in error["details"]["errors"]]


def test_tipo_de_comida_no_solicitado_da_error_controlado():
    use_provider(StubProvider(json.dumps(valid_proposal())))
    body = payload()
    body["meal_types"] = ["breakfast", "lunch", "afternoon_snack"]

    response = post(body)

    assert response.status_code == 502
    assert ["meals", 3, "meal_type"] in [v["loc"] for v in response.json()["error"]["details"]["errors"]]


# --- Falla y timeout del proveedor -----------------------------------------------


def test_falla_del_proveedor_da_error_controlado_sin_respuesta_cruda():
    use_provider(FakeProvider(scenario="provider_error"))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "PROVIDER_ERROR"
    assert error["details"]["generation"]["raw_response"] is None
    assert error["details"]["errors"] is None


def test_timeout_informado_por_el_proveedor_da_504():
    use_provider(FakeProvider(scenario="timeout"))

    response = post(payload())

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "PROVIDER_TIMEOUT"


def test_proveedor_que_no_responde_dentro_del_limite_da_504():
    use_provider(StubProvider(json.dumps(valid_proposal()), delay_seconds=1))
    app.dependency_overrides[get_settings] = lambda: Settings(
        ai_provider="fake", provider_timeout_seconds=0.05, fake_provider_scenario="ok"
    )

    response = post(payload())

    assert response.status_code == 504
    error = response.json()["error"]
    assert error["code"] == "PROVIDER_TIMEOUT"
    assert error["details"]["generation"]["raw_response"] is None


def test_escenario_de_salida_invalida_del_proveedor_simulado_da_error_controlado():
    use_provider(FakeProvider(scenario="invalid_output"))

    response = post(payload())

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "INVALID_PROVIDER_OUTPUT"


# --- Recuperación y citas (DA-55) ------------------------------------------------


def test_la_respuesta_trae_la_recuperacion_y_el_simulado_cita_un_fragmento_enviado():
    use_provider(FakeProvider())

    body = post(payload()).json()

    retrieval = body["generation"]["retrieval"]
    assert retrieval["status"] == "ok"
    assert retrieval["query_version"] == "consulta_v5"
    assert retrieval["corpus_version"] == "corpus-prueba"
    codes = [fragment["code"] for fragment in retrieval["fragments"]]
    assert codes == [f"F{n}" for n in range(1, len(codes) + 1)]
    first = retrieval["fragments"][0]
    assert {"fragment_id", "document_id", "title", "organization", "year", "page", "url", "score"} <= set(first)
    assert first["sentences"] == ["Primera oración.", "Segunda oración.", "Tercera oración."]
    assert body["proposal"]["citations"] == [
        {"field": "situational_diagnosis", "fragment_code": "F1", "sentences": [1]}
    ]


def test_el_prompt_lleva_los_fragmentos_con_sus_oraciones_numeradas():
    provider = use_provider(StubProvider(json.dumps(valid_proposal())))

    post(payload())

    prompt = provider.prompts[-1]
    assert "F1 · Guía de práctica clínica sobre enfermedad celíaca (Ministerio de Salud de la Nación, 2016), p. 43" in prompt
    assert "F1.2 Segunda oración." in prompt
    assert prompt.index("F1 · ") < prompt.index("Contexto del paciente")


def citing(*citations):
    proposal = valid_proposal()
    proposal["citations"] = list(citations)
    return json.dumps(proposal)


def cite(code="F1", sentences=(1,), field="situational_diagnosis"):
    return {"field": field, "fragment_code": code, "sentences": list(sentences)}


def test_una_cita_valida_se_acepta():
    use_provider(StubProvider(citing(cite("F1", [1, 3]), cite("F2", [2], "contextual_recommendations"))))

    response = post(payload())

    assert response.status_code == 200
    assert len(response.json()["proposal"]["citations"]) == 2


def test_las_marcas_de_cita_se_quitan_del_texto_y_quedan_en_la_respuesta_cruda():
    proposal = valid_proposal()
    proposal["situational_diagnosis"] = "Tiene diabetes tipo 2. [citation removed]"
    proposal["contextual_recommendations"] = "Elegí cereales integrales. [1]"
    proposal["citations"] = [cite("F1", [1])]
    use_provider(StubProvider(json.dumps(proposal)))

    body = post(payload()).json()

    assert body["proposal"]["situational_diagnosis"] == "Tiene diabetes tipo 2."
    assert body["proposal"]["contextual_recommendations"] == "Elegí cereales integrales."
    assert len(body["proposal"]["citations"]) == 1
    assert "[citation removed]" in body["generation"]["raw_response"]


def test_las_notas_del_modelo_se_quitan_de_un_texto_y_quedan_en_la_respuesta_cruda():
    proposal = valid_proposal()
    proposal["general_recommendations"] = "Tratà de tomar agua. [Not allowed?]"
    use_provider(StubProvider(json.dumps(proposal)))

    body = post(payload()).json()

    assert body["proposal"]["general_recommendations"] == "Tratá de tomar agua."
    assert json.loads(body["generation"]["raw_response"]) == proposal


@pytest.mark.parametrize("text", ["[citation omitted]", "[sic]"])
def test_un_texto_con_solo_marcas_o_notas_da_error_controlado(text):
    proposal = valid_proposal()
    proposal["contextual_recommendations"] = text
    use_provider(StubProvider(json.dumps(proposal)))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "INVALID_PROVIDER_OUTPUT"
    assert {
        "loc": ["contextual_recommendations"],
        "msg": "Texto vacío después de quitar las marcas y notas del modelo",
    } in error["details"]["errors"]


@pytest.mark.parametrize(
    ("citation", "loc", "msg"),
    [
        pytest.param(cite("F99"), ["citations", 0, "fragment_code"], "Código de fragmento no enviado",
                     id="codigo-no-enviado"),
        pytest.param(cite("F1", [2, 4]), ["citations", 0, "sentences", 1], "Oración inexistente en el fragmento",
                     id="oracion-inexistente"),
    ],
)
def test_una_cita_que_no_se_puede_verificar_da_error_controlado(citation, loc, msg):
    use_provider(StubProvider(citing(citation)))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "INVALID_PROVIDER_OUTPUT"
    assert {"loc": loc, "msg": msg} in error["details"]["errors"]
    assert error["details"]["generation"]["retrieval"]["status"] == "ok"


def test_citas_sin_fragmentos_recuperados_dan_error_controlado():
    use_provider(StubProvider(citing(cite("F1"))))
    usar_recuperador(recuperador_falso(almacen=AlmacenFalso(por_alcance={})))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert {"loc": ["citations"], "msg": "Citas sin fragmentos recuperados"} in error["details"]["errors"]
    assert error["details"]["generation"]["retrieval"]["status"] == "empty"


@pytest.mark.parametrize(
    "citations",
    [
        pytest.param([cite(field="objectives")], id="campo-que-no-puede-citar"),
        pytest.param([cite()] * 21, id="mas-de-20-citas"),
        pytest.param([cite(sentences=[])], id="sin-oraciones"),
        pytest.param([cite(sentences=[1, 2, 3, 4, 5, 6])], id="mas-de-5-oraciones"),
        pytest.param([cite(sentences=[1, 1])], id="oracion-repetida"),
        pytest.param([cite(sentences=[0])], id="oracion-cero"),
        pytest.param([cite(code="f1")], id="codigo-mal-formado"),
        pytest.param([cite() | {"quote": "texto copiado"}], id="cita-copiada"),
    ],
)
def test_una_cita_fuera_del_esquema_da_error_controlado(citations):
    use_provider(StubProvider(citing(*citations)))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "INVALID_PROVIDER_OUTPUT"
    assert any(violation["loc"][0] == "citations" for violation in error["details"]["errors"])


def test_escenario_de_cita_invalida_del_proveedor_simulado_da_error_controlado():
    use_provider(FakeProvider(scenario="invalid_citation"))

    response = post(payload())

    assert response.status_code == 502
    assert response.json()["error"]["details"]["errors"] == [
        {"loc": ["citations", 0, "fragment_code"], "msg": "Código de fragmento no enviado"}
    ]


@pytest.mark.parametrize(
    ("recuperador", "reason"),
    [
        pytest.param(lambda: recuperador_falso(almacen=AlmacenFalso(fallas=100)), "database", id="base-caida"),
        pytest.param(lambda: recuperador_falso(embeddings=EmbeddingsFalsos(falla=True)), "model", id="sin-modelo"),
        pytest.param(lambda: recuperador_falso(almacen=AlmacenFalso(demora=0.5), timeout_seconds=0.05), "timeout",
                     id="timeout"),
    ],
)
def test_con_la_recuperacion_caida_la_generacion_sigue_sin_fragmentos_ni_citas(recuperador, reason):
    use_provider(FakeProvider())
    usar_recuperador(recuperador())

    response = post(payload())

    assert response.status_code == 200
    body = response.json()
    assert body["proposal"]["citations"] == []
    retrieval = body["generation"]["retrieval"]
    assert (retrieval["status"], retrieval["reason"], retrieval["fragments"]) == ("unavailable", reason, [])


def test_sin_fragmentos_el_prompt_lo_dice_y_pide_la_regla_sin_afirmaciones_clinicas():
    provider = use_provider(StubProvider(json.dumps(valid_proposal())))
    usar_recuperador(recuperador_falso(almacen=AlmacenFalso(fallas=100)))

    assert post(payload()).status_code == 200
    assert "No hay fragmentos para esta propuesta." in provider.prompts[-1]


def test_con_rag_deshabilitado_se_genera_con_la_misma_plantilla_sin_recuperar():
    provider = use_provider(StubProvider(json.dumps(valid_proposal())))
    almacen = AlmacenFalso()
    usar_recuperador(recuperador_falso(almacen=almacen, habilitado=False))

    generation = post(payload()).json()["generation"]

    assert generation["template_version"] == "plan_proposal_v17"
    assert generation["retrieval"]["status"] == "disabled"
    assert almacen.busquedas == []
    assert "No hay fragmentos para esta propuesta." in provider.prompts[-1]


def test_una_plantilla_sin_bibliografia_no_recupera():
    use_provider(FakeProvider())
    almacen = AlmacenFalso()
    usar_recuperador(recuperador_falso(almacen=almacen))
    app.dependency_overrides[get_settings] = lambda: Settings(
        ai_provider="fake", provider_timeout_seconds=5, fake_provider_scenario="ok", plan_template="plan_proposal_v9"
    )

    body = post(payload()).json()

    assert body["generation"]["retrieval"]["status"] == "disabled"
    assert body["proposal"]["citations"] == []
    assert almacen.busquedas == []


def test_un_error_del_proveedor_informa_tambien_la_recuperacion():
    use_provider(FakeProvider(scenario="provider_error"))

    error = post(payload()).json()["error"]

    assert error["details"]["generation"]["retrieval"]["status"] == "ok"
