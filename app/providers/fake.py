import json
from collections.abc import Sequence
from enum import StrEnum

from app.providers.base import (
    ProviderFailureError,
    ProviderOutput,
    ProviderTimeoutError,
)
from app.providers.schema import PLAN_PROPOSAL, RECIPE_PROPOSAL, OutputFormat
from app.schemas.plan_proposal import FoodCategoryType, MealType, PlanProposalRequest
from app.schemas.recipe_proposal import RecipeProposalRequest
from app.schemas.recuperacion import RetrievedFragment


class FakeScenario(StrEnum):
    ok = "ok"
    invalid_output = "invalid_output"
    # Una cita a un fragmento que no se envió (DA-55): el mismo 502 que otra salida inválida.
    invalid_citation = "invalid_citation"
    timeout = "timeout"
    provider_error = "provider_error"


# Categorías que arman cada opción, en orden. Solo sirven para que la propuesta
# simulada se parezca a un plan: no es una regla de composición (eso es del backend).
_MEAL_CATEGORIES = {
    MealType.breakfast: [FoodCategoryType.infusion, FoodCategoryType.carbohydrate, FoodCategoryType.fiber],
    MealType.afternoon_snack: [FoodCategoryType.infusion, FoodCategoryType.carbohydrate, FoodCategoryType.fiber],
    MealType.lunch: [FoodCategoryType.protein, FoodCategoryType.carbohydrate, FoodCategoryType.vegetable],
    MealType.dinner: [FoodCategoryType.protein, FoodCategoryType.carbohydrate, FoodCategoryType.vegetable],
}

_SIMULATED = "[Propuesta simulada]"

# Cada propuesta lleva un ítem no reconocido, para probar el bloqueo y su reemplazo (DA-26,
# DA-30). El texto no puede ser el nombre de un alimento: parecería una falla del catálogo.
_UNRECOGNIZED = "[Ítem simulado fuera del catálogo]"


class FakeProvider:
    """Proveedor determinístico para validar el flujo sin llamar a un proveedor
    externo (riesgo 11). La misma solicitud da siempre la misma respuesta, y el
    escenario permite provocar cada error controlado.
    """

    name = "fake"
    model = "fake-deterministic"

    def __init__(self, scenario: str = FakeScenario.ok):
        self.scenario = FakeScenario(scenario)

    async def generate(
        self,
        prompt: str,
        request: PlanProposalRequest | RecipeProposalRequest,
        fragments: Sequence[RetrievedFragment] = (),
        output_format: OutputFormat = PLAN_PROPOSAL,
    ) -> ProviderOutput:
        if self.scenario is FakeScenario.timeout:
            raise ProviderTimeoutError("Timeout simulado")
        if self.scenario is FakeScenario.provider_error:
            raise ProviderFailureError("Falla simulada del proveedor")

        if output_format is RECIPE_PROPOSAL:
            recipe = simulated_recipe(request)
            if self.scenario is FakeScenario.invalid_output:
                recipe["calories"] = 450
            # invalid_citation no aplica: una receta no lleva citas.
            return ProviderOutput(text=json.dumps(recipe, ensure_ascii=False))

        proposal = simulated_proposal(request, fragments)
        if self.scenario is FakeScenario.invalid_output:
            # Una cantidad es justo lo que el contrato no admite (RF-35).
            proposal["meals"][0]["calories"] = 1800
        if self.scenario is FakeScenario.invalid_citation:
            proposal["citations"] = [{"field": "situational_diagnosis", "fragment_code": "F99", "sentences": [1]}]
        return ProviderOutput(text=json.dumps(proposal, ensure_ascii=False))


def simulated_proposal(request: PlanProposalRequest, fragments: Sequence[RetrievedFragment] = ()) -> dict:
    # Con fragmentos, el diagnóstico cita la primera oración del primero: así el flujo de
    # las citas se prueba de punta a punta sin costo (riesgo 11).
    citations = []
    if fragments:
        citations = [{"field": "situational_diagnosis", "fragment_code": fragments[0].code, "sentences": [1]}]
    return {
        "situational_diagnosis": f"{_SIMULATED} Diagnóstico situacional a completar por el profesional.",
        "introduction": f"{_SIMULATED} Introducción del plan alimentario.",
        "objectives": f"{_SIMULATED} Objetivos acordados en la consulta.",
        "general_recommendations": f"{_SIMULATED} Recomendaciones generales.",
        "contextual_recommendations": f"{_SIMULATED} Recomendaciones según el contexto de cocina y trabajo.",
        "thematic_recommendations": f"{_SIMULATED} Recomendaciones temáticas.",
        "meals": [_meal(meal_type, request) for meal_type in request.meal_types],
        "citations": citations,
    }


def simulated_recipe(request: RecipeProposalRequest) -> dict:
    foods = []
    for category in _MEAL_CATEGORIES[request.meal_type]:
        food = next((food for food in request.foods if category in food.categories and food not in foods), None)
        if food:
            foods.append(food)
    foods = foods or request.foods[:1]
    return {
        "name": f"Receta simulada {len(request.plan_recipes) + 1}",
        "preparation": "1. Preparar los ingredientes.\n2. Combinar y servir.",
        "cooking_method": request.cooking_methods[0].value,
        "time_minutes": 20,
        "meal_types": [request.meal_type.value],
        "ingredients": [{"code": food.code, "quantity_description": "1 porción"} for food in foods],
    }


def _meal(meal_type: MealType, request: PlanProposalRequest) -> dict:
    options = [_option(meal_type, request, index) for index in range(2)]
    recipe = next((r for r in request.candidate_recipes if meal_type in r.meal_types), None)
    if recipe:
        options.append({"description": "Opción con receta", "items": [{"type": "recipe", "code": recipe.code}]})
    if meal_type is request.meal_types[0]:
        options[0]["items"].append({"type": "free_text", "text": _UNRECOGNIZED})

    instructions = None
    if meal_type is MealType.breakfast:
        instructions = "Si no hay tiempo antes de salir, puede repartirse en dos momentos de la mañana."
    return {"meal_type": meal_type.value, "instructions": instructions, "options": options}


def _option(meal_type: MealType, request: PlanProposalRequest, index: int) -> dict:
    items = []
    for category in _MEAL_CATEGORIES[meal_type]:
        foods = [food for food in request.catalog.foods if category in food.categories]
        if foods:
            items.append({"type": "food", "code": foods[index % len(foods)].code})
    if index == 1 and request.catalog.food_groups:
        items.append({"type": "food_group", "code": request.catalog.food_groups[0].code})
    if not items:
        items.append({"type": "food", "code": request.catalog.foods[index % len(request.catalog.foods)].code})
    return {"description": f"Opción {index + 1}", "items": _without_repeats(items)}


def _without_repeats(items: list[dict]) -> list[dict]:
    unique = []
    for item in items:
        if item not in unique:
            unique.append(item)
    return unique
