"""Consultas de la recuperación, solo con datos estructurados (T49, T79, T86; DA-55, punto 4,
DA-63, DA-64 y DA-71; RNF-07).

Entran únicamente:
- los nombres de las condiciones de tipo `pathology` (nombres del catálogo de patologías,
  que cura el administrador);
- las categorías de objetivo (`goal_categories`): algunas tienen guía propia;
- la población (`population`): franja de edad y estado fisiológico, que calcula el
  backend sin enviar fechas;
- el tipo y el nombre de catálogo del alimento o grupo de las alergias, intolerancias y
  rechazos;
- los tipos de comida pedidos.

Nunca entran `goal` (texto libre), las observaciones de las condiciones, los textos de
cocina, trabajo, hábitos o comidas fuera del hogar, ni las preferencias.

Cada patología, y cada población y objetivo con guía propia, dan varias consultas fijas, una
por aspecto, y cada restricción una consulta de reemplazo. Una población o un objetivo sin
guía no suma consultas: buscaría lo mismo que las de base, y le quitaría lugares a las guías
propias del paciente (DA-71). Además, todo paciente suma las consultas de base: las de una alimentación
saludable, solo en los documentos generales (GAPA y su Manual, FAO/OMS). Así ningún
paciente queda sin bibliografía, y las pautas generales llegan también al que tiene
patología. Las frases y los alcances están versionados como `consulta_v5`. El
prefijo `query: ` que exige e5 lo agrega `E5Embeddings.embed_query`. Cambiar una frase
o un alcance es una versión nueva: la versión viaja en `retrieval.query_version` y la calibración
(`app/rag/calibracion.py`) se vuelve a correr.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from app.schemas.plan_proposal import (
    ConditionType,
    GoalCategory,
    MealType,
    PlanProposalRequest,
    Population,
)

QUERY_VERSION = "consulta_v5"

# El alcance de los documentos de interés general: toda consulta busca también en ellos, y
# las consultas de base y casi todas las de restricciones buscan solo en ellos.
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
    # La GAPA y su Manual cubren su pauta; el descenso de peso llega por `goal_categories`,
    # no por la patología, porque hay hígado graso sin exceso de peso (DA-56).
    "higado graso": (),
    "enfermedad hepatica grasa": (),
}

# Objetivo → alcances (DA-71). Una tupla vacía es un objetivo sin guía propia: no suma
# consultas.
ALCANCES_POR_OBJETIVO: dict[GoalCategory, tuple[str, ...]] = {
    GoalCategory.LOSE_WEIGHT: ("lose_weight",),
    GoalCategory.MAINTAIN_WEIGHT: (),
    GoalCategory.GAIN_WEIGHT: (),
    GoalCategory.GAIN_MUSCLE: ("deporte",),
    GoalCategory.SPORTS_PERFORMANCE: ("deporte",),
    GoalCategory.IMPROVE_HABITS: (),
    GoalCategory.OTHER: (),
}

# Objetivo y población → alcances, en lugar de los del objetivo solo (DA-71): subir de peso
# tiene guía solo para las personas mayores.
ALCANCES_POR_OBJETIVO_Y_POBLACION: dict[tuple[GoalCategory, Population], tuple[str, ...]] = {
    (GoalCategory.GAIN_WEIGHT, Population.OLDER_ADULT): ("bajo_peso_mayores",),
}

# Población → alcances, con el mismo criterio. La GAPA es para mayores de 2 años: la niñez
# y la adolescencia no tienen guía propia en el corpus (DA-65, DA-71).
ALCANCES_POR_POBLACION: dict[Population, tuple[str, ...]] = {
    Population.CHILD: (),
    Population.ADOLESCENT: (),
    Population.OLDER_ADULT: ("personas_mayores",),
    Population.PREGNANCY: ("embarazo",),
    Population.LACTATION: ("lactancia",),
}

# A quién nombra cada consulta, si tiene guía. La patología va con su nombre del catálogo.
_PERSONA_CON_PATOLOGIA = "una persona con {patologia}"
_PERSONA_POR_OBJETIVO = {
    GoalCategory.LOSE_WEIGHT: "una persona que necesita bajar de peso",
    GoalCategory.GAIN_WEIGHT: "una persona con bajo peso que necesita subir de peso",
    GoalCategory.GAIN_MUSCLE: "una persona que quiere aumentar su masa muscular",
    GoalCategory.SPORTS_PERFORMANCE: "una persona que hace deporte",
}
_PERSONA_POR_POBLACION = {
    Population.OLDER_ADULT: "una persona mayor",
    Population.PREGNANCY: "una mujer embarazada",
    Population.LACTATION: "una mujer que amamanta",
}

# Una frase por aspecto: qué priorizar, qué limitar y cómo repartir las comidas.
_ASPECTOS = (
    "alimentos que conviene priorizar en {comidas} de {persona}",
    "alimentos y bebidas que conviene limitar o evitar en la alimentación de {persona}",
    "cómo distribuir los alimentos entre {comidas} de {persona}",
)

# Las consultas de base, para cualquier paciente: los mismos aspectos, sin persona, con el
# vocabulario de la GAPA. La segunda nombra los grupos de los mensajes de la p. 27 (lácteos,
# legumbres e integrales, pescado, aceite), que con las otras tres no llegaban nunca
# (calibración del 10/12/2026, DA-63). El orden importa: el cupo de base se llena por puesto.
_BASE = (
    "alimentos que conviene priorizar en {comidas} para una alimentación saludable",
    (
        "consumir lácteos descremados, legumbres, cereales integrales, pescado y aceite crudo en una "
        "alimentación saludable"
    ),
    "alimentos y bebidas que conviene limitar o evitar en una alimentación saludable",
    "cómo distribuir los alimentos entre {comidas} en una alimentación saludable",
)

# Una consulta por alergia, intolerancia o rechazo, con el nombre de catálogo del alimento o
# grupo: qué lo reemplaza sin perder sus nutrientes.
_RESTRICCION = (
    "qué alimentos reemplazan a {nombre} para cubrir sus nutrientes en la alimentación de "
    "una persona que no consume {nombre}"
)
_TIPOS_DE_RESTRICCION = (ConditionType.allergy, ConditionType.intolerance, ConditionType.rejection)

# Intolerancia, por nombre de catálogo normalizado → alcances (DA-71). Las demás restricciones
# buscan solo en los generales. Una alergia a la leche no usa esta tabla a propósito: un
# producto sin lactosa tiene las proteínas de la leche.
ALCANCES_POR_INTOLERANCIA: dict[str, tuple[str, ...]] = {
    "leche": ("lactosa",),
    "leches y yogures": ("lactosa",),
    "lacteos": ("lactosa",),
    "lactosa": ("lactosa",),
}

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
# Ídem para las restricciones, que suman una consulta cada una. Con los topes y lo que
# admite el contrato (dos poblaciones, a lo sumo tres objetivos con consultas: uno de peso,
# masa muscular y deporte), una solicitud da a lo sumo 5×3 + 2×3 + 3×3 + 3 + 4 = 37
# consultas.
MAX_RESTRICCIONES = 3


@dataclass(frozen=True)
class Restriccion:
    """Una alergia, intolerancia o rechazo, con el nombre de catálogo del alimento o grupo."""

    tipo: ConditionType
    nombre: str


@dataclass(frozen=True)
class DatosDeConsulta:
    """Lo único que la recuperación puede usar del paciente."""

    patologias: tuple[str, ...] = ()
    goal_categories: tuple[GoalCategory, ...] = ()
    population: tuple[Population, ...] = ()
    meal_types: tuple[MealType, ...] = tuple(_ORDEN_COMIDAS)
    restricciones: tuple[Restriccion, ...] = ()


@dataclass(frozen=True)
class Consulta:
    texto: str
    # Los alcances en los que busca, con los generales incluidos. None: todo el corpus.
    alcances: tuple[str, ...] | None
    # Una consulta de base (alimentación saludable), que el recuperador une aparte, con su
    # cupo (`Parametros.cupo_base`), para que no desplace a las del paciente.
    de_base: bool = False


def desde_solicitud_de_plan(request: PlanProposalRequest) -> DatosDeConsulta:
    """Los datos de consulta de una solicitud de plan: las patologías, las categorías de
    objetivo, la población, las restricciones (tipo y nombre) y las comidas. Nada más del
    contexto."""
    return DatosDeConsulta(
        patologias=tuple(c.name for c in request.conditions if c.type is ConditionType.pathology),
        goal_categories=tuple(request.goal_categories),
        population=tuple(request.population),
        meal_types=tuple(request.meal_types),
        restricciones=tuple(
            Restriccion(c.type, c.name) for c in request.conditions if c.type in _TIPOS_DE_RESTRICCION
        ),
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


def alcances_de_objetivo(objetivo: GoalCategory, population: tuple[Population, ...]) -> tuple[str, ...]:
    """Los alcances de un objetivo, sin los generales; vacío si no tiene guía. Si hay una guía
    para ese objetivo en la población del paciente, reemplaza a la del objetivo solo."""
    for poblacion in population:
        cruzados = ALCANCES_POR_OBJETIVO_Y_POBLACION.get((objetivo, poblacion))
        if cruzados is not None:
            return cruzados
    return ALCANCES_POR_OBJETIVO[objetivo]


def alcances_de_restriccion(restricciones: tuple[Restriccion, ...], nombre: str) -> tuple[str, ...]:
    """Los alcances de la restricción de `nombre`, con los generales. Una alergia a cualquiera
    de los alimentos de un alcance lo anula para todos: con alergia a los lácteos e
    intolerancia a la leche, vale la alergia."""
    clave = normalizar(nombre)

    def de(tipo: ConditionType) -> list[str]:
        return [normalizar(r.nombre) for r in restricciones if r.tipo is tipo]

    if clave not in de(ConditionType.intolerance):
        return (GENERAL,)
    con_alergia = {a for n in de(ConditionType.allergy) for a in ALCANCES_POR_INTOLERANCIA.get(n, ())}
    propios = tuple(a for a in ALCANCES_POR_INTOLERANCIA.get(clave, ()) if a not in con_alergia)
    return (*propios, GENERAL)


def _comidas(meal_types: tuple[MealType, ...]) -> str:
    nombres = [_COMIDAS[m] for m in _ORDEN_COMIDAS if m in meal_types]
    if len(nombres) == 1:
        return f"el {nombres[0]}"
    return f"el {', '.join(nombres[:-1])} y {nombres[-1]}"


def _frases(persona: str, comidas: str) -> list[str]:
    return [aspecto.format(persona=persona, comidas=comidas) for aspecto in _ASPECTOS]


def _sin_repetidos(nombres: tuple[str, ...], tope: int) -> list[str]:
    """Los nombres en el orden en que llegan, sin repetidos (normalizados) y hasta `tope`."""
    vistas: set[str] = set()
    unicos = []
    for nombre in nombres:
        clave = normalizar(nombre)
        if clave and clave not in vistas:
            vistas.add(clave)
            unicos.append(nombre)
    return unicos[:tope]


def _en_frase(nombre: str) -> str:
    return " ".join(nombre.split()).lower()


def armar(datos: DatosDeConsulta) -> list[Consulta]:
    """Las consultas de `datos`, en orden: patologías, población, objetivos, restricciones
    y las de base. Poblaciones y objetivos van en el orden de su enum, sin repetidos. Nunca
    está vacía: las de base van siempre."""
    comidas = _comidas(datos.meal_types or tuple(_ORDEN_COMIDAS))
    consultas: list[Consulta] = []
    for nombre in _sin_repetidos(datos.patologias, MAX_PATOLOGIAS):
        persona = _PERSONA_CON_PATOLOGIA.format(patologia=_en_frase(nombre))
        alcances = alcances_de_patologia(nombre)
        consultas += [Consulta(frase, alcances) for frase in _frases(persona, comidas)]
    for poblacion in (p for p in Population if p in datos.population):
        if propios := ALCANCES_POR_POBLACION[poblacion]:
            persona = _PERSONA_POR_POBLACION[poblacion]
            consultas += [Consulta(frase, (*propios, GENERAL)) for frase in _frases(persona, comidas)]
    for objetivo in (o for o in GoalCategory if o in datos.goal_categories):
        if propios := alcances_de_objetivo(objetivo, datos.population):
            persona = _PERSONA_POR_OBJETIVO[objetivo]
            consultas += [Consulta(frase, (*propios, GENERAL)) for frase in _frases(persona, comidas)]
    for nombre in _sin_repetidos(tuple(r.nombre for r in datos.restricciones), MAX_RESTRICCIONES):
        alcances = alcances_de_restriccion(datos.restricciones, nombre)
        consultas.append(Consulta(_RESTRICCION.format(nombre=_en_frase(nombre)), alcances))
    consultas += [Consulta(frase.format(comidas=comidas), (GENERAL,), de_base=True) for frase in _BASE]
    return consultas
