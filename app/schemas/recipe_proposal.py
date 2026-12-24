"""Contrato de POST /recipe-proposals (T69; RF-39, DA-70).

Como el del plan: la entrada es el contexto anonimizado que arma el backend, y ningún
modelo admite campos fuera de los declarados (extra="forbid", RNF-07). La salida es una
receta con los ingredientes como códigos de los alimentos enviados. No usa el RAG: una
receta no tiene textos con afirmaciones clínicas que citar.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.generation import (
    ContractViolation,
    GenerationErrorCode,
    ProviderCallInfo,
)
from app.schemas.plan_proposal import (
    Code,
    Condition,
    ContractModel,
    CookingContext,
    CookingMethod,
    FoodCategoryType,
    GoalCategory,
    MealType,
    Name,
    OutsideHomeContext,
    _ensure_unique,
)

# Mismos topes que recipe.schema.js de nutria-backend: una propuesta válida se tiene que
# poder guardar sin cambios.
RecipeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PreparationText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
QuantityText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


# --- Entrada ---------------------------------------------------------------------


class RecipeCatalogFood(ContractModel):
    """Alimento permitido para el paciente. Sin grupos: un ingrediente es siempre un
    alimento."""

    code: Code
    name: Name
    categories: list[FoodCategoryType] = Field(default_factory=list, max_length=7)


RECIPE_PROPOSAL_REQUEST_EXAMPLE = {
    "meal_type": "lunch",
    "goal_categories": ["improve_habits"],
    "conditions": [
        {"type": "pathology", "name": "Celiaquía"},
        {"type": "preference", "name": "Pescado"},
    ],
    "cooking": {
        "cooks": True,
        "likes_cooking": False,
        "cooking_time": "30 minutos por día",
        "has_oven": True,
        "has_stovetop": False,
        "has_microwave": True,
        "minutes_per_day": 30,
    },
    "outside_home": {
        "meals_outside_home": "Almuerza en el trabajo",
        "outside_equipment": "Heladera y microondas",
    },
    "cooking_methods": ["oven", "microwave", "no_cooking"],
    "plan_recipes": ["Tarta de verduras sin TACC"],
    "foods": [
        {"code": "A1", "name": "Zanahoria", "categories": ["vegetable", "fiber"]},
        {"code": "A2", "name": "Zapallito", "categories": ["vegetable"]},
        {"code": "A3", "name": "Merluza", "categories": ["protein"]},
        {"code": "A4", "name": "Arroz", "categories": ["carbohydrate"]},
        {"code": "A5", "name": "Aceite de oliva", "categories": ["healthy_fat"]},
    ],
}


class RecipeProposalRequest(ContractModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [RECIPE_PROPOSAL_REQUEST_EXAMPLE]})

    meal_type: MealType
    goal_categories: list[GoalCategory] = Field(default_factory=list, max_length=len(GoalCategory))
    conditions: list[Condition] = Field(default_factory=list, max_length=100)
    cooking: CookingContext = Field(default_factory=CookingContext)
    outside_home: OutsideHomeContext = Field(default_factory=OutsideHomeContext)
    cooking_methods: list[CookingMethod] = Field(
        min_length=1,
        max_length=len(CookingMethod),
        description="Los métodos que el paciente puede usar, según si cocina y su equipamiento. Los decide el backend.",
    )
    plan_recipes: list[Name] = Field(
        default_factory=list,
        max_length=100,
        description="Nombres de las recetas que el borrador ya tiene, para no proponer una repetida.",
    )
    foods: list[RecipeCatalogFood] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _no_repeats(self):
        _ensure_unique(self.goal_categories, "goal_categories")
        _ensure_unique(self.cooking_methods, "cooking_methods")
        _ensure_unique([food.code for food in self.foods], "foods")
        return self


# --- Salida ----------------------------------------------------------------------


class ProposedIngredient(ContractModel):
    code: Code
    quantity_description: QuantityText = Field(description='Medida casera, por ejemplo "1 taza".')


class RecipeProposal(ContractModel):
    name: RecipeName
    preparation: PreparationText
    cooking_method: CookingMethod
    time_minutes: int = Field(gt=0, le=1440)
    meal_types: list[MealType] = Field(min_length=1, max_length=4)
    ingredients: list[ProposedIngredient] = Field(min_length=1, max_length=50)

    def violations_against(self, request: RecipeProposalRequest) -> list[ContractViolation]:
        """Lo que la receta no puede tener respecto de la solicitud: un ingrediente que no
        se envió o repetido, y un método que el paciente no puede usar. Que la receta sirva
        para la comida pedida lo advierte el motor de reglas del backend (R-06)."""
        violations = []
        if self.cooking_method not in request.cooking_methods:
            violations.append(
                ContractViolation(loc=["cooking_method"], msg=f"Método {self.cooking_method.value} no permitido")
            )
        for index, meal_type in enumerate(self.meal_types):
            if meal_type in self.meal_types[:index]:
                violations.append(ContractViolation(loc=["meal_types", index], msg="Tipo de comida repetido"))
        known = {food.code for food in request.foods}
        seen = set()
        for index, ingredient in enumerate(self.ingredients):
            loc = ["ingredients", index, "code"]
            if ingredient.code not in known:
                violations.append(
                    ContractViolation(loc=loc, msg=f"Código {ingredient.code} no está entre los alimentos enviados")
                )
            elif ingredient.code in seen:
                violations.append(ContractViolation(loc=loc, msg="Ingrediente repetido"))
            seen.add(ingredient.code)
        return violations


class RecipeProposalResponse(BaseModel):
    proposal: RecipeProposal
    generation: ProviderCallInfo


# --- Errores controlados ---------------------------------------------------------


class RecipeGenerationErrorDetails(BaseModel):
    generation: ProviderCallInfo
    errors: list[ContractViolation] | None = Field(
        default=None, description="Solo en INVALID_PROVIDER_OUTPUT: qué parte de la respuesta no respeta el contrato."
    )


class RecipeGenerationErrorBody(BaseModel):
    code: GenerationErrorCode
    message: str
    details: RecipeGenerationErrorDetails


class RecipeGenerationErrorResponse(BaseModel):
    """Los mismos códigos y formato que los errores de la generación del plan, sin
    `generation.retrieval`."""

    error: RecipeGenerationErrorBody
