"""Consultas de la recuperación, solo con datos estructurados (T49; DA-55, punto 4; RNF-07).

Entran únicamente:
- los nombres de las condiciones de tipo `pathology` (nombres del catálogo de patologías,
  que cura el administrador);
- la categoría de objetivo (`goal_category`): `lose_weight` consulta y `other` no;
- los tipos de comida pedidos.

Nunca entran `goal` (texto libre), las observaciones, los textos de cocina, trabajo,
hábitos o comidas fuera del hogar, ni las alergias, intolerancias, rechazos o
preferencias.

Cada patología y cada objetivo dan varias consultas fijas, una por aspecto, versionadas
como `consulta_v1`. El prefijo `query: ` que exige e5 lo agrega
`E5Embeddings.embed_query`. Cambiar una frase es una versión nueva: la versión viaja en
`retrieval.query_version` y la calibración (`app/rag/calibracion.py`) se vuelve a correr.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from app.schemas.plan_proposal import (
    ConditionType,
    GoalCategory,
    MealType,
    PlanProposalRequest,
)

QUERY_VERSION = "consulta_v1"

# El alcance de los documentos de interés general: toda consulta busca también en ellos.
GENERAL = "general"

# Nombre de patología del catálogo (normalizado con `normalizar`) → alcances del corpus
# (`documento.alcance`, docs/corpus-rag.md). Una tupla vacía busca solo en los
# generales. Una patología que no está acá busca en todo el corpus.
ALCANCES_POR_PATOLOGIA: dict[str, tuple[str, ...]] = {
    # La GPC DM2 es solo de tipo 2 y cubre la prediabetes (DA-56). `Diabetes`, sin tipo,
    # es la patología del catálogo hasta que T80 la separe.
    "diabetes": ("diabetes",),
    "diabetes tipo 2": ("diabetes",),
    "diabetes mellitus tipo 2": ("diabetes",),
    "prediabetes": ("diabetes",),
    # Sin fuente en el corpus: solo los generales, para que no recupere la GPC DM2 (T80).
    "diabetes tipo 1": (),
    "diabetes mellitus tipo 1": (),
    "hipertension": ("hipertension",),
    "hipertension arterial": ("hipertension",),
    "celiaquia": ("celiaquia",),
    "enfermedad celiaca": ("celiaquia",),
    "dislipemia": ("cardiovascular",),
    "dislipidemia": ("cardiovascular",),
    "enfermedad cardiovascular": ("cardiovascular",),
    "cardiopatia": ("cardiovascular",),
    "enfermedad renal cronica": ("renal",),
    "insuficiencia renal cronica": ("renal",),
    # La GAPA y su Manual cubren su pauta; el descenso de peso llega por `goal_category`,
    # no por la patología, porque hay hígado graso sin exceso de peso (DA-56).
    "higado graso": (),
    "enfermedad hepatica grasa": (),
}

ALCANCES_POR_OBJETIVO: dict[GoalCategory, tuple[str, ...]] = {
    GoalCategory.LOSE_WEIGHT: ("lose_weight",),
}

# A quién nombra cada consulta. La patología va con su nombre del catálogo.
_PERSONA_CON_PATOLOGIA = "una persona con {patologia}"
_PERSONA_POR_OBJETIVO = {GoalCategory.LOSE_WEIGHT: "una persona que necesita bajar de peso"}

# Una frase por aspecto: qué priorizar, qué limitar y cómo repartir las comidas.
_ASPECTOS = (
    "alimentos que conviene priorizar en {comidas} de {persona}",
    "alimentos y bebidas que conviene limitar o evitar en la alimentación de {persona}",
    "cómo distribuir los alimentos entre {comidas} de {persona}",
)

_COMIDAS = {
    MealType.breakfast: "desayuno",
    MealType.lunch: "almuerzo",
    MealType.afternoon_snack: "merienda",
    MealType.dinner: "cena",
}
_ORDEN_COMIDAS = list(_COMIDAS)

# Tope de patologías que consultan, en el orden en que llegan: cada una suma tres
# consultas, y la recuperación tiene un tiempo máximo (RAG_TIMEOUT_SECONDS).
MAX_PATOLOGIAS = 5


@dataclass(frozen=True)
class DatosDeConsulta:
    """Lo único que la recuperación puede usar del paciente."""

    patologias: tuple[str, ...] = ()
    goal_category: GoalCategory | None = None
    meal_types: tuple[MealType, ...] = tuple(_ORDEN_COMIDAS)


@dataclass(frozen=True)
class Consulta:
    texto: str
    # Los alcances en los que busca, con los generales incluidos. None: todo el corpus.
    alcances: tuple[str, ...] | None


def desde_solicitud_de_plan(request: PlanProposalRequest) -> DatosDeConsulta:
    """Los datos de consulta de una solicitud de plan: las patologías, la categoría de
    objetivo y las comidas. Nada más del contexto."""
    return DatosDeConsulta(
        patologias=tuple(c.name for c in request.conditions if c.type is ConditionType.pathology),
        goal_category=request.goal_category,
        meal_types=tuple(request.meal_types),
    )


def normalizar(nombre: str) -> str:
    """Minúsculas, sin tildes y con un solo espacio: los nombres del catálogo no
    distinguen mayúsculas (`docs/decisiones/nombres-de-catalogo-sin-distinguir-mayusculas.md`)."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", nombre) if not unicodedata.combining(c)
    )
    return " ".join(sin_tildes.casefold().split())


def alcances_de_patologia(nombre: str) -> tuple[str, ...] | None:
    """Los alcances en los que busca una patología, con los generales. None: la tabla no
    la conoce y busca en todo el corpus."""
    alcances = ALCANCES_POR_PATOLOGIA.get(normalizar(nombre))
    if alcances is None:
        return None
    return (*alcances, GENERAL)


def _comidas(meal_types: tuple[MealType, ...]) -> str:
    nombres = [_COMIDAS[m] for m in _ORDEN_COMIDAS if m in meal_types]
    if len(nombres) == 1:
        return f"el {nombres[0]}"
    return f"el {', '.join(nombres[:-1])} y {nombres[-1]}"


def _frases(persona: str, comidas: str) -> list[str]:
    return [aspecto.format(persona=persona, comidas=comidas) for aspecto in _ASPECTOS]


def armar(datos: DatosDeConsulta) -> list[Consulta]:
    """Las consultas de `datos`. Una lista vacía: no hay nada que consultar."""
    comidas = _comidas(datos.meal_types or tuple(_ORDEN_COMIDAS))
    consultas: list[Consulta] = []
    vistas: set[str] = set()
    patologias = []
    for nombre in datos.patologias:
        clave = normalizar(nombre)
        if clave and clave not in vistas:
            vistas.add(clave)
            patologias.append(nombre)
    for nombre in patologias[:MAX_PATOLOGIAS]:
        persona = _PERSONA_CON_PATOLOGIA.format(patologia=" ".join(nombre.split()).lower())
        alcances = alcances_de_patologia(nombre)
        consultas += [Consulta(frase, alcances) for frase in _frases(persona, comidas)]
    if datos.goal_category in ALCANCES_POR_OBJETIVO:
        alcances = (*ALCANCES_POR_OBJETIVO[datos.goal_category], GENERAL)
        persona = _PERSONA_POR_OBJETIVO[datos.goal_category]
        consultas += [Consulta(frase, alcances) for frase in _frases(persona, comidas)]
    return consultas
