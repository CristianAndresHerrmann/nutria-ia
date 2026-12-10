"""Contrato de POST /plan-proposals.

La entrada es el contexto anonimizado que arma el backend: ningún modelo admite
campos fuera de los declarados (extra="forbid"), así un dato identificatorio que se
cuele da 422 antes de llegar al proveedor (RNF-07). La salida es la propuesta tal
como la mapea el backend sobre plan → comidas → opciones → ítems (DA-27), sin
cantidades, gramos ni calorías (RF-35).
"""

from collections.abc import Sequence
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.recuperacion import FragmentCode, RetrievalInfo, RetrievedFragment

# Los enums replican los de schema.prisma de nutria-backend.


class MealType(StrEnum):
    breakfast = "breakfast"
    lunch = "lunch"
    afternoon_snack = "afternoon_snack"
    dinner = "dinner"


class ConditionType(StrEnum):
    pathology = "pathology"
    allergy = "allergy"
    intolerance = "intolerance"
    rejection = "rejection"
    preference = "preference"


class FoodCategoryType(StrEnum):
    protein = "protein"
    carbohydrate = "carbohydrate"
    fiber = "fiber"
    vegetable = "vegetable"
    healthy_fat = "healthy_fat"
    infusion = "infusion"
    complementary = "complementary"


class GoalCategory(StrEnum):
    """Categoría del objetivo del paciente (T61, T79): el paciente puede tener varias.
    Bajar, mantener y subir de peso son excluyentes entre sí (lo valida el backend)."""

    LOSE_WEIGHT = "lose_weight"
    MAINTAIN_WEIGHT = "maintain_weight"
    GAIN_WEIGHT = "gain_weight"
    GAIN_MUSCLE = "gain_muscle"
    SPORTS_PERFORMANCE = "sports_performance"
    IMPROVE_HABITS = "improve_habits"
    OTHER = "other"


class Population(StrEnum):
    """Población del paciente a la fecha de la generación (T79): la franja de edad
    (niñez, adolescencia, persona mayor) y el estado fisiológico vigente. El backend
    la calcula y nunca envía la fecha de nacimiento ni las fechas del estado."""

    CHILD = "child"
    ADOLESCENT = "adolescent"
    OLDER_ADULT = "older_adult"
    PREGNANCY = "pregnancy"
    LACTATION = "lactation"


class CookingMethod(StrEnum):
    oven = "oven"
    stovetop = "stovetop"
    microwave = "microwave"
    no_cooking = "no_cooking"


# Códigos cortos que asigna el backend a cada elemento del catálogo enviado. El
# servicio no conoce los UUID: el backend traduce de vuelta.
Code = Annotated[str, StringConstraints(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ContextText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
ProposalText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
ItemText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Entrada ---------------------------------------------------------------------


class Condition(ContractModel):
    """Condición del paciente, solo con el nombre de la patología, alimento o grupo.

    Las observaciones no viajan: son texto libre y pueden traer datos personales.
    """

    type: ConditionType
    name: Name


class CookingContext(ContractModel):
    """Contexto de cocina (RF-08)."""

    cooks: bool | None = None
    likes_cooking: bool | None = None
    cooking_time: ContextText | None = None
    home_equipment: ContextText | None = None
    usual_shopping_place: ContextText | None = None
    # Estructurados (T62). El backend ya sacó las recetas de un equipo que el
    # paciente no tiene. Los minutos por día son un dato y no filtran: el tiempo
    # de una receta es una referencia, no un límite (DA-50, plan_proposal_v9).
    has_oven: bool | None = None
    has_stovetop: bool | None = None
    has_microwave: bool | None = None
    minutes_per_day: int | None = Field(default=None, gt=0, le=1440)


class OutsideHomeContext(ContractModel):
    """Comidas fuera del hogar y medios para conservarlas o calentarlas (RF-09)."""

    meals_outside_home: ContextText | None = None
    outside_equipment: ContextText | None = None


class WorkContext(ContractModel):
    """Ocupación y contexto laboral, con regularidad de horarios (RF-10)."""

    occupation: ContextText | None = None
    work_context: ContextText | None = None


class Habits(ContractModel):
    """Hábitos (RF-06)."""

    physical_activity: ContextText | None = None
    smoking: ContextText | None = None
    alcohol: ContextText | None = None
    meal_schedule: ContextText | None = None
    sleep_schedule: ContextText | None = None


class CatalogFoodGroup(ContractModel):
    code: Code
    name: Name
    categories: list[FoodCategoryType] = Field(
        default_factory=list,
        max_length=7,
        description="Categorías que garantiza un ítem del grupo: las que comparten todos sus alimentos (DA-30, T60).",
    )


class CatalogFood(ContractModel):
    code: Code
    name: Name
    group_code: Code | None = Field(
        default=None,
        description="Grupo del alimento, si se ofrece. Falta cuando el grupo contiene algo excluido para el paciente (DA-40).",
    )
    categories: list[FoodCategoryType] = Field(default_factory=list, max_length=7)


class Catalog(ContractModel):
    """Subconjunto del catálogo permitido para el paciente, ya sin los alimentos
    rechazados (RF-37) ni los grupos que contienen alguno (DA-40). Lo arma el
    backend."""

    food_groups: list[CatalogFoodGroup] = Field(default_factory=list, max_length=500)
    foods: list[CatalogFood] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _codes_are_consistent(self):
        _ensure_unique([group.code for group in self.food_groups], "food_groups")
        _ensure_unique([food.code for food in self.foods], "foods")
        group_codes = {group.code for group in self.food_groups}
        unknown = sorted({food.group_code for food in self.foods if food.group_code is not None} - group_codes)
        if unknown:
            raise ValueError(f"group_code sin grupo en food_groups: {', '.join(unknown)}")
        return self


class CandidateRecipe(ContractModel):
    code: Code
    name: Name
    meal_types: list[MealType] = Field(min_length=1, max_length=4)
    cooking_method: CookingMethod | None = None
    time_minutes: int | None = Field(default=None, gt=0, le=1440)
    ingredients: list[Code] = Field(
        default_factory=list,
        max_length=50,
        description="Códigos de catalog.foods de los ingredientes de la receta (T60). Son datos de la receta, no resultados del motor de reglas.",
    )


class ExpectedComposition(ContractModel):
    """Categorías que se esperan en cada opción de una comida (RF-26, DA-29). Las
    envía el backend desde la misma configuración con la que el motor de reglas
    valida la composición (T60): orientan a la IA, y el motor las sigue validando."""

    breakfast: list[FoodCategoryType] | None = Field(default=None, max_length=7)
    lunch: list[FoodCategoryType] | None = Field(default=None, max_length=7)
    afternoon_snack: list[FoodCategoryType] | None = Field(default=None, max_length=7)
    dinner: list[FoodCategoryType] | None = Field(default=None, max_length=7)


PLAN_PROPOSAL_REQUEST_EXAMPLE = {
    "meal_types": ["breakfast", "lunch", "afternoon_snack", "dinner"],
    "expected_composition": {
        "breakfast": ["protein", "carbohydrate"],
        "lunch": ["vegetable", "protein", "carbohydrate"],
        "afternoon_snack": ["protein", "carbohydrate"],
        "dinner": ["vegetable", "protein", "carbohydrate"],
    },
    "goal": "Ordenar las comidas de la semana",
    "goal_categories": ["improve_habits"],
    "population": [],
    "conditions": [
        {"type": "pathology", "name": "Celiaquía"},
        {"type": "preference", "name": "Pescado"},
    ],
    "cooking": {
        "cooks": True,
        "likes_cooking": False,
        "cooking_time": "30 minutos por día",
        "home_equipment": "Horno y microondas",
        "usual_shopping_place": "Supermercado del barrio",
        "has_oven": True,
        "has_stovetop": False,
        "has_microwave": True,
        "minutes_per_day": 30,
    },
    "outside_home": {
        "meals_outside_home": "Almuerza en el trabajo",
        "outside_equipment": "Heladera y microondas",
    },
    "work": {"occupation": "Empleo administrativo", "work_context": "Horario fijo de 8 a 16"},
    "habits": {
        "physical_activity": "Camina 30 minutos tres veces por semana",
        "smoking": "No fuma",
        "alcohol": "Ocasional",
        "meal_schedule": "Desayuno 7, almuerzo 13, merienda 17, cena 21",
        "sleep_schedule": "De 23 a 6:30",
    },
    "catalog": {
        "food_groups": [
            {"code": "G1", "name": "Frutas", "categories": ["fiber"]},
            {"code": "G2", "name": "Verduras", "categories": ["vegetable"]},
            {"code": "G3", "name": "Carnes"},
            {"code": "G4", "name": "Cereales sin TACC"},
            {"code": "G5", "name": "Lácteos"},
            {"code": "G6", "name": "Infusiones"},
        ],
        "foods": [
            {"code": "A1", "name": "Manzana", "group_code": "G1", "categories": ["fiber"]},
            {"code": "A2", "name": "Zanahoria", "group_code": "G2", "categories": ["vegetable", "fiber"]},
            {"code": "A3", "name": "Zapallito", "group_code": "G2", "categories": ["vegetable"]},
            {"code": "A4", "name": "Pollo", "group_code": "G3", "categories": ["protein"]},
            {"code": "A5", "name": "Merluza", "group_code": "G3", "categories": ["protein"]},
            {"code": "A6", "name": "Arroz", "group_code": "G4", "categories": ["carbohydrate"]},
            {"code": "A7", "name": "Yogur natural", "group_code": "G5", "categories": ["protein"]},
            {"code": "A8", "name": "Té", "group_code": "G6", "categories": ["infusion"]},
        ],
    },
    "candidate_recipes": [
        {
            "code": "R1",
            "name": "Tarta de verduras sin TACC",
            "meal_types": ["lunch", "dinner"],
            "cooking_method": "oven",
            "time_minutes": 40,
            "ingredients": ["A2", "A3"],
        }
    ],
}


class PlanProposalRequest(ContractModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [PLAN_PROPOSAL_REQUEST_EXAMPLE]})

    meal_types: list[MealType] = Field(min_length=1, max_length=4)
    expected_composition: ExpectedComposition = Field(default_factory=ExpectedComposition)
    goal: ContextText | None = None
    goal_categories: list[GoalCategory] = Field(default_factory=list, max_length=len(GoalCategory))
    population: list[Population] = Field(default_factory=list, max_length=2)
    conditions: list[Condition] = Field(default_factory=list, max_length=100)
    cooking: CookingContext = Field(default_factory=CookingContext)
    outside_home: OutsideHomeContext = Field(default_factory=OutsideHomeContext)
    work: WorkContext = Field(default_factory=WorkContext)
    habits: Habits = Field(default_factory=Habits)
    catalog: Catalog
    candidate_recipes: list[CandidateRecipe] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _no_repeats(self):
        _ensure_unique(self.meal_types, "meal_types")
        _ensure_unique(self.goal_categories, "goal_categories")
        _ensure_unique(self.population, "population")
        _ensure_unique([recipe.code for recipe in self.candidate_recipes], "candidate_recipes")
        food_codes = {food.code for food in self.catalog.foods}
        unknown = sorted({code for recipe in self.candidate_recipes for code in recipe.ingredients} - food_codes)
        if unknown:
            raise ValueError(f"ingredients con códigos que no están en catalog.foods: {', '.join(unknown)}")
        return self


def _ensure_unique(values, field):
    repeated = sorted({str(value) for value in values if values.count(value) > 1})
    if repeated:
        raise ValueError(f"{field} tiene valores repetidos: {', '.join(repeated)}")


# --- Salida ----------------------------------------------------------------------


class FoodItem(ContractModel):
    type: Literal["food"]
    code: Code


class FoodGroupItem(ContractModel):
    """Referencia genérica, como "una fruta"."""

    type: Literal["food_group"]
    code: Code


class RecipeItem(ContractModel):
    type: Literal["recipe"]
    code: Code


class FreeTextItem(ContractModel):
    """Lo que el modelo no encontró en el catálogo. El backend lo guarda como ítem no
    reconocido con el texto original (DA-26)."""

    type: Literal["free_text"]
    text: ItemText


ProposalItem = Annotated[FoodItem | FoodGroupItem | RecipeItem | FreeTextItem, Field(discriminator="type")]


class ProposedOption(ContractModel):
    description: ShortText | None = None
    items: list[ProposalItem] = Field(min_length=1, max_length=15)


class ProposedMeal(ContractModel):
    meal_type: MealType
    # Fraccionamiento como indicación textual al paciente (RF-36).
    instructions: ShortText | None = None
    options: list[ProposedOption] = Field(min_length=1, max_length=10)


class Citation(ContractModel):
    """Cita de una afirmación clínica (DA-55, opción B): el fragmento enviado que la
    respalda y los números de sus oraciones. La IA no copia texto: el texto citado lo
    arma el backend con `generation.retrieval.fragments[].sentences`."""

    field: Literal["situational_diagnosis", "contextual_recommendations"] = Field(
        description="El único texto, de los dos que pueden tener afirmaciones clínicas, que la cita respalda."
    )
    fragment_code: FragmentCode = Field(description="Uno de los códigos enviados en el prompt (`F1`…`Fn`).")
    sentences: list[Annotated[int, Field(ge=1)]] = Field(
        min_length=1, max_length=5, description="Números de las oraciones del fragmento, sin repetir (la 1 es la primera)."
    )

    @model_validator(mode="after")
    def _no_repeats(self):
        _ensure_unique(self.sentences, "sentences")
        return self


class ContractViolation(BaseModel):
    loc: list[str | int]
    msg: str


class PlanProposal(ContractModel):
    """Propuesta del modelo (RF-34). Las recomendaciones clínicas no están: salen del
    catálogo que elige el profesional (DA-16), no las redacta la IA (DA-28). Solo el
    diagnóstico situacional y las recomendaciones contextuales pueden tener afirmaciones
    clínicas, y solo con un fragmento citado (DA-55)."""

    situational_diagnosis: ProposalText
    introduction: ProposalText
    objectives: ProposalText
    general_recommendations: ProposalText
    contextual_recommendations: ProposalText
    thematic_recommendations: ProposalText
    meals: list[ProposedMeal] = Field(min_length=1, max_length=4)
    citations: list[Citation] = Field(default_factory=list, max_length=20)

    def violations_against(
        self, request: PlanProposalRequest, fragments: Sequence[RetrievedFragment] = ()
    ) -> list[ContractViolation]:
        """Lo que la propuesta no puede tener respecto de la solicitud que la originó y
        de los fragmentos enviados: comidas distintas de las pedidas, códigos que no se
        enviaron y citas que no se pueden verificar."""
        violations = self._citation_violations(fragments)
        seen = []
        for meal_index, meal in enumerate(self.meals):
            if meal.meal_type in seen:
                violations.append(ContractViolation(loc=["meals", meal_index, "meal_type"], msg="Tipo de comida repetido"))
            elif meal.meal_type not in request.meal_types:
                violations.append(ContractViolation(loc=["meals", meal_index, "meal_type"], msg="Tipo de comida no solicitado"))
            seen.append(meal.meal_type)
        missing = [meal_type.value for meal_type in request.meal_types if meal_type not in seen]
        if missing:
            violations.append(ContractViolation(loc=["meals"], msg=f"Faltan tipos de comida solicitados: {', '.join(missing)}"))

        known_codes = {
            "food": {food.code for food in request.catalog.foods},
            "food_group": {group.code for group in request.catalog.food_groups},
            "recipe": {recipe.code for recipe in request.candidate_recipes},
        }
        for meal_index, meal in enumerate(self.meals):
            for option_index, option in enumerate(meal.options):
                for item_index, item in enumerate(option.items):
                    if item.type != "free_text" and item.code not in known_codes[item.type]:
                        violations.append(
                            ContractViolation(
                                loc=["meals", meal_index, "options", option_index, "items", item_index, "code"],
                                msg=f"Código {item.code} no está entre los de tipo {item.type} enviados",
                            )
                        )
        return violations

    def _citation_violations(self, fragments: Sequence[RetrievedFragment]) -> list[ContractViolation]:
        """Control de existencia, como el de los códigos del catálogo (DA-55, punto 2)."""
        if not self.citations:
            return []
        if not fragments:
            return [ContractViolation(loc=["citations"], msg="Citas sin fragmentos recuperados")]
        sentences_per_fragment = {fragment.code: len(fragment.sentences) for fragment in fragments}
        violations = []
        for index, citation in enumerate(self.citations):
            available = sentences_per_fragment.get(citation.fragment_code)
            if available is None:
                violations.append(
                    ContractViolation(loc=["citations", index, "fragment_code"], msg="Código de fragmento no enviado")
                )
                continue
            for position, sentence in enumerate(citation.sentences):
                if sentence > available:
                    violations.append(
                        ContractViolation(
                            loc=["citations", index, "sentences", position], msg="Oración inexistente en el fragmento"
                        )
                    )
        return violations


class GenerationInfo(BaseModel):
    """Datos de la llamada al proveedor que el backend registra en ai_generation
    (RF-41, RNF-11)."""

    provider: str
    model: str
    template_version: str
    duration_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = Field(default=None, description="Incluye los tokens de razonamiento.")
    reasoning_tokens: int | None = Field(
        default=None,
        description="Parte de output_tokens que el modelo usó para razonar. Null si el proveedor no la informa.",
    )
    raw_response: str | None = Field(
        default=None, description="Respuesta cruda del proveedor. Null solo si no respondió (timeout o falla)."
    )
    retrieval: RetrievalInfo = Field(
        description="La recuperación del RAG: los fragmentos enviados en el prompt, o por qué no hubo (DA-55)."
    )


class PlanProposalResponse(BaseModel):
    proposal: PlanProposal
    generation: GenerationInfo


# --- Errores controlados ---------------------------------------------------------


class GenerationErrorCode(StrEnum):
    provider_timeout = "PROVIDER_TIMEOUT"
    provider_error = "PROVIDER_ERROR"
    invalid_provider_output = "INVALID_PROVIDER_OUTPUT"


class GenerationErrorDetails(BaseModel):
    generation: GenerationInfo
    errors: list[ContractViolation] | None = Field(
        default=None, description="Solo en INVALID_PROVIDER_OUTPUT: qué parte de la respuesta no respeta el contrato."
    )


class GenerationErrorBody(BaseModel):
    code: GenerationErrorCode
    message: str
    details: GenerationErrorDetails


class GenerationErrorResponse(BaseModel):
    """Mismo formato que los errores del backend: { error: { code, message, details } }."""

    error: GenerationErrorBody
