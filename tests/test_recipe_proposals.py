import asyncio
import copy
import json

import jsonschema
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.prompts import render_recipe_prompt
from app.providers import get_provider
from app.providers.base import (
    ProviderFailureError,
    ProviderOutput,
    ProviderTimeoutError,
)
from app.providers.fake import FakeProvider, simulated_recipe
from app.providers.gemini import gemini_schema
from app.providers.schema import RECIPE_PROPOSAL, response_schema
from app.schemas.recipe_proposal import (
    RECIPE_PROPOSAL_REQUEST_EXAMPLE,
    RecipeProposal,
    RecipeProposalRequest,
)

client = TestClient(app)


class StubProvider:
    name = "stub"
    model = "stub-model"

    def __init__(self, text="", error=None):
        self.text = text
        self.error = error
        self.prompts = []
        self.formats = []

    async def generate(self, prompt, request, fragments=(), output_format=None):
        self.prompts.append(prompt)
        self.formats.append(output_format)
        if self.error:
            raise self.error
        return ProviderOutput(text=self.text, input_tokens=10, output_tokens=20, reasoning_tokens=5)


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def use_provider(provider):
    app.dependency_overrides[get_provider] = lambda: provider
    return provider


def payload(**overrides):
    return {**copy.deepcopy(RECIPE_PROPOSAL_REQUEST_EXAMPLE), **overrides}


def valid_recipe(**overrides):
    return {
        "name": "Merluza con zapallito",
        "preparation": "1. Cortar.\n2. Hornear.",
        "cooking_method": "oven",
        "time_minutes": 35,
        "meal_types": ["lunch", "dinner"],
        "ingredients": [
            {"code": "A3", "quantity_description": "1 filet"},
            {"code": "A2", "quantity_description": "1 unidad"},
        ],
        **overrides,
    }


def post(body):
    return client.post("/recipe-proposals", json=body)


def test_devuelve_la_receta_y_los_datos_de_la_generacion_sin_recuperacion():
    provider = use_provider(StubProvider(json.dumps(valid_recipe())))

    response = post(payload())

    assert response.status_code == 200
    body = response.json()
    assert body["proposal"] == valid_recipe()
    assert body["generation"].pop("duration_ms") >= 0
    assert body["generation"] == {
        "provider": "stub",
        "model": "stub-model",
        "template_version": "recipe_proposal_v1",
        "input_tokens": 10,
        "output_tokens": 20,
        "reasoning_tokens": 5,
        "raw_response": json.dumps(valid_recipe()),
    }
    assert provider.formats == [RECIPE_PROPOSAL]


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"patient_name": "Persona Ficticia"}, id="dato-identificatorio"),
        pytest.param({"cooking": {"cooks": True, "address": "Calle 1"}}, id="campo-de-mas-anidado"),
        pytest.param({"conditions": [{"type": "allergy", "name": "Leche", "observations": "x"}]}, id="observaciones"),
        pytest.param({"foods": []}, id="sin-alimentos"),
        pytest.param({"cooking_methods": []}, id="sin-metodos"),
        pytest.param({"foods": [{"code": "A1", "name": "Pan"}, {"code": "A1", "name": "Queso"}]}, id="codigo-repetido"),
        pytest.param({"meal_type": "brunch"}, id="comida-desconocida"),
    ],
)
def test_una_solicitud_fuera_de_contrato_da_422_sin_llamar_al_proveedor(change):
    provider = use_provider(StubProvider(json.dumps(valid_recipe())))

    assert post(payload(**change)).status_code == 422
    assert provider.prompts == []


@pytest.mark.parametrize(
    ("change", "loc"),
    [
        pytest.param({"ingredients": [{"code": "A99", "quantity_description": "1 taza"}]},
                     ["ingredients", 0, "code"], id="codigo-inventado"),
        pytest.param({"ingredients": [{"code": "A3", "quantity_description": "1 filet"}] * 2},
                     ["ingredients", 1, "code"], id="ingrediente-repetido"),
        pytest.param({"ingredients": [{"code": "A3", "quantity_description": "1", "grams": 100}]},
                     ["ingredients", 0, "grams"], id="campo-gramos"),
        pytest.param({"cooking_method": "stovetop"}, ["cooking_method"], id="metodo-no-permitido"),
        pytest.param({"meal_types": ["lunch", "lunch"]}, ["meal_types", 1], id="comida-repetida"),
        pytest.param({"time_minutes": 0}, ["time_minutes"], id="tiempo-cero"),
        pytest.param({"name": "x" * 101}, ["name"], id="nombre-largo"),
        pytest.param({"calories": 450}, ["calories"], id="campo-calorias"),
    ],
)
def test_una_salida_invalida_da_502_con_su_ubicacion_y_la_respuesta_cruda(change, loc):
    text = json.dumps(valid_recipe(**change))
    use_provider(StubProvider(text))

    response = post(payload())

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "INVALID_PROVIDER_OUTPUT"
    assert [violation["loc"] for violation in error["details"]["errors"]] == [loc]
    assert error["details"]["generation"]["raw_response"] == text


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (ProviderTimeoutError("lento"), 504, "PROVIDER_TIMEOUT"),
        (ProviderFailureError("caído"), 502, "PROVIDER_ERROR"),
    ],
)
def test_una_falla_del_proveedor_da_un_error_controlado_con_sus_datos(failure, status, code):
    use_provider(StubProvider(error=failure))

    response = post(payload())

    assert response.status_code == status
    error = response.json()["error"]
    assert error["code"] == code
    assert error["details"]["generation"]["raw_response"] is None
    assert error["details"]["generation"]["template_version"] == "recipe_proposal_v1"


def test_una_receta_que_no_sirve_para_la_comida_pedida_no_se_rechaza_aca():
    # Lo advierte el motor de reglas del backend (R-06).
    use_provider(StubProvider(json.dumps(valid_recipe(meal_types=["breakfast"]))))

    assert post(payload()).status_code == 200


def test_el_simulado_es_deterministico_y_cumple_el_contrato():
    use_provider(FakeProvider())

    first, second = post(payload()), post(payload())

    assert first.status_code == 200
    assert first.json()["proposal"] == second.json()["proposal"]


def test_el_simulado_con_un_solo_alimento_tambien_arma_una_receta():
    request = RecipeProposalRequest.model_validate(payload(foods=[{"code": "A1", "name": "Agua"}]))

    proposal = RecipeProposal.model_validate_json(json.dumps(simulated_recipe(request)), strict=True)

    assert proposal.violations_against(request) == []


def test_el_simulado_provoca_la_salida_invalida():
    request = RecipeProposalRequest.model_validate(payload())
    output = asyncio.run(
        FakeProvider(scenario="invalid_output").generate("prompt", request, output_format=RECIPE_PROPOSAL)
    )

    assert "calories" in json.loads(output.text)


def test_el_prompt_lleva_el_contexto_y_las_reglas_de_la_receta():
    request = RecipeProposalRequest.model_validate(payload())

    prompt = render_recipe_prompt(request)

    assert request.model_dump_json(indent=2) in prompt
    assert "$context" not in prompt
    assert "No escribas gramos" in prompt
    assert 'distinta de las de "plan_recipes"' in prompt
    assert 'Si "outside_home" indica' in prompt
    assert "No hagas afirmaciones clínicas" in prompt


def test_el_esquema_que_se_le_pide_al_proveedor_sale_del_contrato_de_la_receta():
    schema = response_schema(RECIPE_PROPOSAL)

    jsonschema.validate(valid_recipe(), schema)
    assert schema["required"] == list(RecipeProposal.model_fields)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(valid_recipe(calories=450), schema)
    assert "maxItems" not in json.dumps(gemini_schema(RECIPE_PROPOSAL))
