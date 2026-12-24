"""Recuperación del RAG (T49, T79, T86; DA-55, puntos 4 y 5, DA-63, DA-64 y DA-71), sin base ni modelo:
almacén y embeddings falsos de conftest.py."""

import asyncio
import copy

import pytest
from conftest import AlmacenFalso, EmbeddingsFalsos, candidato, recuperador_falso

from app.schemas.plan_proposal import (
    PLAN_PROPOSAL_REQUEST_EXAMPLE,
    ConditionType,
    GoalCategory,
    MealType,
    PlanProposalRequest,
    Population,
)
from app.services.recuperacion import (
    DatosDeConsulta,
    Parametros,
    Restriccion,
    desde_solicitud_de_plan,
)
from app.services.recuperacion.almacen import url_asincronica
from app.services.recuperacion.consultas import (
    ALCANCES_POR_OBJETIVO,
    ALCANCES_POR_POBLACION,
    MAX_RESTRICCIONES,
    alcances_de_patologia,
    armar,
    normalizar,
)


def recuperar(recuperador, datos):
    return asyncio.run(recuperador.recuperar(datos))


def propias(consultas):
    """Las consultas del paciente, sin las de base."""
    return [c for c in consultas if not c.de_base]


BASE = [
    "alimentos que conviene priorizar en el desayuno, almuerzo, merienda y cena para una alimentación saludable",
    "consumir lácteos descremados, legumbres, cereales integrales, pescado y aceite crudo en una alimentación saludable",
    "alimentos y bebidas que conviene limitar o evitar en una alimentación saludable",
    "cómo distribuir los alimentos entre el desayuno, almuerzo, merienda y cena en una alimentación saludable",
]


# --- Alcances (DA-55, DA-56, T80) --------------------------------------------------


@pytest.mark.parametrize(
    ("nombre", "alcances"),
    [
        ("Diabetes", ("diabetes", "general")),
        ("Diabetes tipo 2", ("diabetes", "general")),
        ("Prediabetes", ("diabetes", "general")),
        ("Diabetes tipo 1", ("general",)),
        ("Hipertensión", ("hipertension", "general")),
        ("HIPERTENSION  arterial", ("hipertension", "general")),
        ("Celiaquía", ("celiaquia", "general")),
        ("Dislipemia", ("cardiovascular", "general")),
        ("Enfermedad renal crónica", ("renal", "general")),
        ("Hígado graso", ("general",)),
        ("Gota", None),
    ],
)
def test_cada_patologia_busca_en_sus_guias_y_en_las_generales(nombre, alcances):
    assert alcances_de_patologia(nombre) == alcances


def test_la_normalizacion_no_distingue_tildes_ni_mayusculas():
    assert normalizar("  Celiaquía ") == normalizar("CELIAQUIA") == "celiaquia"


def test_bajar_de_peso_consulta_su_guia_y_otro_objetivo_solo_las_de_base():
    con_objetivo = propias(armar(DatosDeConsulta(goal_categories=(GoalCategory.LOSE_WEIGHT,))))
    assert len(con_objetivo) == 3
    assert {c.alcances for c in con_objetivo} == {("lose_weight", "general")}
    assert propias(armar(DatosDeConsulta(goal_categories=(GoalCategory.OTHER,)))) == []


@pytest.mark.parametrize(
    ("objetivo", "alcances", "persona"),
    [
        (GoalCategory.LOSE_WEIGHT, ("lose_weight", "general"), "una persona que necesita bajar de peso"),
        (GoalCategory.GAIN_MUSCLE, ("deporte", "general"), "una persona que quiere aumentar su masa muscular"),
        (GoalCategory.SPORTS_PERFORMANCE, ("deporte", "general"), "una persona que hace deporte"),
    ],
)
def test_cada_objetivo_con_guia_busca_en_sus_guias_y_en_las_generales(objetivo, alcances, persona):
    consultas = propias(armar(DatosDeConsulta(goal_categories=(objetivo,))))

    assert len(consultas) == 3
    assert {c.alcances for c in consultas} == {alcances}
    assert all(persona in c.texto for c in consultas)


@pytest.mark.parametrize(
    "datos",
    [
        DatosDeConsulta(goal_categories=(GoalCategory.IMPROVE_HABITS, GoalCategory.OTHER)),
        DatosDeConsulta(goal_categories=(GoalCategory.MAINTAIN_WEIGHT,)),
        DatosDeConsulta(goal_categories=(GoalCategory.GAIN_WEIGHT,)),
        DatosDeConsulta(population=(Population.CHILD,)),
        DatosDeConsulta(population=(Population.ADOLESCENT,)),
    ],
)
def test_un_objetivo_o_una_poblacion_sin_guia_deja_solo_las_consultas_de_base(datos):
    assert [c.texto for c in armar(datos)] == BASE


def test_las_tablas_de_alcances_cubren_todos_los_objetivos_y_poblaciones():
    assert set(ALCANCES_POR_OBJETIVO) == set(GoalCategory)
    assert set(ALCANCES_POR_POBLACION) == set(Population)


@pytest.mark.parametrize(
    ("poblacion", "alcances", "persona"),
    [
        (Population.OLDER_ADULT, ("personas_mayores", "general"), "una persona mayor"),
        (Population.PREGNANCY, ("embarazo", "general"), "una mujer embarazada"),
        (Population.LACTATION, ("lactancia", "general"), "una mujer que amamanta"),
    ],
)
def test_cada_poblacion_con_guia_busca_en_sus_guias_y_en_las_generales(poblacion, alcances, persona):
    consultas = propias(armar(DatosDeConsulta(population=(poblacion,))))

    assert len(consultas) == 3
    assert {c.alcances for c in consultas} == {alcances}
    assert all(persona in c.texto for c in consultas)


@pytest.mark.parametrize(
    ("poblacion", "alcances"),
    [
        ((), set()),
        ((Population.ADOLESCENT,), set()),
        ((Population.OLDER_ADULT,), {("bajo_peso_mayores", "general")}),
        ((Population.LACTATION, Population.OLDER_ADULT), {("bajo_peso_mayores", "general")}),
    ],
)
def test_subir_de_peso_tiene_guia_propia_solo_para_personas_mayores(poblacion, alcances):
    consultas = armar(DatosDeConsulta(goal_categories=(GoalCategory.GAIN_WEIGHT,), population=poblacion))

    assert {c.alcances for c in consultas if "subir de peso" in c.texto} == alcances


def test_un_adolescente_deportista_busca_solo_en_la_guia_de_deporte():
    """La adolescencia no tiene guía: sus consultas le quitaban lugares a la de deporte (DA-71)."""
    datos = DatosDeConsulta(goal_categories=(GoalCategory.SPORTS_PERFORMANCE,), population=(Population.ADOLESCENT,))

    assert [c.alcances for c in propias(armar(datos))] == [("deporte", "general")] * 3


def test_varios_objetivos_y_poblaciones_van_en_el_orden_del_enum_sin_repetidos():
    datos = DatosDeConsulta(
        goal_categories=(GoalCategory.SPORTS_PERFORMANCE, GoalCategory.GAIN_WEIGHT, GoalCategory.GAIN_WEIGHT),
        population=(Population.LACTATION, Population.OLDER_ADULT),
    )

    primeras = [c.texto for c in propias(armar(datos))][::3]
    comidas = "el desayuno, almuerzo, merienda y cena"
    assert primeras == [
        f"alimentos que conviene priorizar en {comidas} de {persona}"
        for persona in (
            "una persona mayor",
            "una mujer que amamanta",
            "una persona con bajo peso que necesita subir de peso",
            "una persona que hace deporte",
        )
    ]


def test_sin_patologia_objetivo_ni_restricciones_consulta_las_de_base_en_los_generales():
    consultas = armar(DatosDeConsulta(goal_categories=(GoalCategory.OTHER,)))

    assert [c.texto for c in consultas] == BASE
    assert all(c.de_base and c.alcances == ("general",) for c in consultas)


def test_las_de_base_van_tambien_con_patologia_y_al_final():
    consultas = armar(DatosDeConsulta(patologias=("Diabetes",), goal_categories=(GoalCategory.LOSE_WEIGHT,)))

    assert [c.de_base for c in consultas] == [False] * 6 + [True] * 4
    assert [c.texto for c in consultas[-4:]] == BASE


def test_cada_restriccion_consulta_su_reemplazo_en_los_generales_con_un_tope():
    rechazos = [Restriccion(ConditionType.rejection, n) for n in ("Lácteos", "lacteos", "Panificados  y harinas")]
    consultas = propias(armar(DatosDeConsulta(restricciones=tuple(rechazos))))
    muchas = propias(armar(DatosDeConsulta(
        restricciones=tuple(Restriccion(ConditionType.intolerance, f"Alimento {n}") for n in range(10))
    )))

    assert [c.texto for c in consultas] == [
        "qué alimentos reemplazan a lácteos para cubrir sus nutrientes en la alimentación de una persona que no consume lácteos",
        (
            "qué alimentos reemplazan a panificados y harinas para cubrir sus nutrientes en la alimentación de una "
            "persona que no consume panificados y harinas"
        ),
    ]
    assert {c.alcances for c in consultas} == {("general",)}
    assert len(muchas) == MAX_RESTRICCIONES


ALERGIA, INTOLERANCIA, RECHAZO = ConditionType.allergy, ConditionType.intolerance, ConditionType.rejection


@pytest.mark.parametrize(
    ("restricciones", "alcances"),
    [
        ([(INTOLERANCIA, "Leche")], [("lactosa", "general")]),
        ([(INTOLERANCIA, "LÁCTEOS")], [("lactosa", "general")]),
        ([(INTOLERANCIA, "Huevo")], [("general",)]),
        # Un producto sin lactosa tiene las proteínas de la leche: no sirve para una alergia.
        ([(ALERGIA, "Leche")], [("general",)]),
        ([(RECHAZO, "Leche")], [("general",)]),
        ([(INTOLERANCIA, "Leche"), (ALERGIA, "leche")], [("general",)]),
        ([(INTOLERANCIA, "Leche"), (ALERGIA, "Lácteos")], [("general",), ("general",)]),
        ([(INTOLERANCIA, "Leche"), (ALERGIA, "Huevo")], [("lactosa", "general"), ("general",)]),
    ],
)
def test_solo_una_intolerancia_a_la_leche_busca_en_la_guia_de_lactosa(restricciones, alcances):
    datos = DatosDeConsulta(restricciones=tuple(Restriccion(tipo, nombre) for tipo, nombre in restricciones))

    assert [c.alcances for c in propias(armar(datos))] == alcances


def test_el_orden_es_patologias_poblacion_objetivos_restricciones_y_base():
    consultas = armar(
        DatosDeConsulta(
            patologias=("Celiaquía",), goal_categories=(GoalCategory.LOSE_WEIGHT,),
            population=(Population.PREGNANCY,),
            restricciones=(Restriccion(ConditionType.allergy, "Huevo"),),
        )
    )

    assert [c.alcances for c in consultas] == [
        *[("celiaquia", "general")] * 3,
        *[("embarazo", "general")] * 3,
        *[("lose_weight", "general")] * 3,
        ("general",),
        *[("general",)] * 4,
    ]


def test_una_patologia_desconocida_busca_en_todo_el_corpus():
    consultas = propias(armar(DatosDeConsulta(patologias=("Gota",))))

    assert [c.alcances for c in consultas] == [None, None, None]
    assert all("una persona con gota" in c.texto for c in consultas)


def test_las_consultas_nombran_las_comidas_pedidas_y_son_fijas():
    consultas = armar(DatosDeConsulta(patologias=("Diabetes",), meal_types=(MealType.dinner, MealType.breakfast)))

    assert [c.texto for c in consultas] == [
        "alimentos que conviene priorizar en el desayuno y cena de una persona con diabetes",
        "alimentos y bebidas que conviene limitar o evitar en la alimentación de una persona con diabetes",
        "cómo distribuir los alimentos entre el desayuno y cena de una persona con diabetes",
        "alimentos que conviene priorizar en el desayuno y cena para una alimentación saludable",
        (
            "consumir lácteos descremados, legumbres, cereales integrales, pescado y aceite crudo en una "
            "alimentación saludable"
        ),
        "alimentos y bebidas que conviene limitar o evitar en una alimentación saludable",
        "cómo distribuir los alimentos entre el desayuno y cena en una alimentación saludable",
    ]


def test_una_patologia_repetida_consulta_una_vez_y_hay_un_tope():
    repetidas = propias(armar(DatosDeConsulta(patologias=("Diabetes", "diabetes", "DIABETES"))))
    muchas = propias(armar(DatosDeConsulta(patologias=tuple(f"Patología {n}" for n in range(10)))))

    assert len(repetidas) == 3
    assert len(muchas) == 3 * 5


# --- La consulta solo lleva datos estructurados (RNF-07) ----------------------------


def test_la_consulta_no_lleva_datos_personales_ni_texto_libre_del_contexto():
    body = copy.deepcopy(PLAN_PROPOSAL_REQUEST_EXAMPLE)
    sensibles = {
        "goal": "Bajar de peso para el casamiento de Ana Pérez, 351-555-1234",
        "conditions": [
            {"type": "pathology", "name": "Diabetes"},
            {"type": "allergy", "name": "Maní"},
            {"type": "intolerance", "name": "Leche"},
            {"type": "rejection", "name": "Hígado"},
            {"type": "preference", "name": "ana.perez@example.com"},
        ],
        "cooking": {"cooking_time": "Cocina su madre, María Gómez", "home_equipment": "Horno de Lucía",
                    "usual_shopping_place": "Almacén de la calle Sarmiento 1234"},
        "outside_home": {"meals_outside_home": "Comedor de la empresa Acme", "outside_equipment": "Heladera"},
        "work": {"occupation": "Enfermera del Hospital Italiano", "work_context": "Turnos rotativos"},
        "habits": {"physical_activity": "Camina con Juan", "smoking": "Fuma desde 2010"},
        "goal_categories": ["lose_weight"],
        "population": ["older_adult"],
    }
    body.update(sensibles)
    request = PlanProposalRequest.model_validate(body)
    almacen = AlmacenFalso()
    embeddings = EmbeddingsFalsos()

    info = recuperar(recuperador_falso(almacen=almacen, embeddings=embeddings), desde_solicitud_de_plan(request))

    textos = info.queries + embeddings.consultas + [busqueda[0] for busqueda in almacen.busquedas]
    assert textos
    # Las preferencias y todo el texto libre quedan afuera. Las restricciones entran solo con
    # su nombre de catálogo, en minúsculas (DA-63).
    prohibidos = ["Ana", "Pérez", "351", "@", "María", "Lucía", "Sarmiento", "Acme", "Hospital", "Juan", "2010",
                  "casamiento", "Heladera", "Turnos", "Enfermera", "ana.perez"]
    for texto in textos:
        for dato in prohibidos:
            assert dato not in texto, f"{dato!r} llegó a la consulta: {texto!r}"
    assert {texto for texto in info.queries} == {c.texto for c in armar(
        DatosDeConsulta(
            patologias=("Diabetes",), goal_categories=(GoalCategory.LOSE_WEIGHT,), population=(Population.OLDER_ADULT,),
            meal_types=tuple(request.meal_types), restricciones=(
                Restriccion(ALERGIA, "Maní"), Restriccion(INTOLERANCIA, "Leche"), Restriccion(RECHAZO, "Hígado"),
            ),
        )
    )}


def test_de_la_solicitud_toma_solo_patologias_objetivos_poblacion_restricciones_y_comidas():
    body = copy.deepcopy(PLAN_PROPOSAL_REQUEST_EXAMPLE)
    body["goal_categories"] = ["gain_weight", "improve_habits"]
    body["population"] = ["older_adult", "lactation"]
    body["conditions"] = [
        {"type": "pathology", "name": "Celiaquía"},
        {"type": "allergy", "name": "Huevo"},
        {"type": "intolerance", "name": "Lácteos"},
        {"type": "rejection", "name": "Legumbres"},
        {"type": "preference", "name": "Frutas"},
    ]
    datos = desde_solicitud_de_plan(PlanProposalRequest.model_validate(body))

    assert datos == DatosDeConsulta(
        patologias=("Celiaquía",), goal_categories=(GoalCategory.GAIN_WEIGHT, GoalCategory.IMPROVE_HABITS),
        population=(Population.OLDER_ADULT, Population.LACTATION), meal_types=tuple(body["meal_types"]),
        restricciones=(
            Restriccion(ALERGIA, "Huevo"), Restriccion(INTOLERANCIA, "Lácteos"), Restriccion(RECHAZO, "Legumbres"),
        ),
    )


# --- Recuperación -------------------------------------------------------------------


def test_sin_patologia_ni_objetivo_con_guia_recupera_de_los_generales():
    almacen = AlmacenFalso()

    info = recuperar(recuperador_falso(almacen=almacen), DatosDeConsulta(goal_categories=(GoalCategory.OTHER,)))

    assert (info.status, info.reason, info.queries) == ("ok", None, BASE)
    assert {f.document_id for f in info.fragments} == {"01"}
    assert {alcances for _, alcances, _ in almacen.busquedas} == {("general",)}


def test_nada_sobre_el_umbral_es_empty():
    recuperador = recuperador_falso(parametros=Parametros(umbral=0.99))

    info = recuperar(recuperador, DatosDeConsulta(patologias=("Celiaquía",)))

    assert info.status == "empty"
    assert info.queries
    assert info.corpus_version == "corpus-prueba"


def test_reparte_cada_consulta_entre_su_guia_y_los_generales():
    almacen = AlmacenFalso()

    info = recuperar(
        recuperador_falso(almacen=almacen, parametros=Parametros(k_por_consulta=4, k_general=1, umbral=0.0)),
        DatosDeConsulta(patologias=("Diabetes",)),
    )

    propias_ = [(alcances, k) for texto, alcances, k in almacen.busquedas if "diabetes" in texto]
    assert set(propias_) == {(("diabetes",), 3), (("general",), 1)}
    assert {f.document_id for f in info.fragments} == {"08", "01"}


def test_sin_reparto_busca_en_la_guia_y_los_generales_juntos():
    almacen = AlmacenFalso()

    recuperar(
        recuperador_falso(almacen=almacen, parametros=Parametros(k_general=None, umbral=0.0)),
        DatosDeConsulta(patologias=("Diabetes",)),
    )

    assert {alcances for texto, alcances, _ in almacen.busquedas if "diabetes" in texto} == {("diabetes", "general")}


def test_une_sin_repetidos_alterna_por_puesto_y_corta_en_el_total():
    por_alcance = {
        "general": [candidato(f"g{n}", "01", n, 0.99 - n / 100) for n in range(1, 8)],
    }
    almacen = AlmacenFalso(por_alcance=por_alcance)
    recuperador = recuperador_falso(almacen=almacen, parametros=Parametros(k_por_consulta=4, total=5, umbral=0.0))

    # Hígado graso va solo a los generales: las tres consultas traen los mismos.
    info = recuperar(recuperador, DatosDeConsulta(patologias=("Hígado graso",)))

    ids = [f.fragment_id for f in info.fragments]
    assert ids == ["g1", "g2", "g3", "g4"]
    assert [f.code for f in info.fragments] == ["F1", "F2", "F3", "F4"]


def test_las_de_base_tienen_su_cupo_y_llenan_lo_que_dejan_las_del_paciente():
    por_alcance = {
        "diabetes": [candidato(f"dm2-{n}", "08", 250 + n, 0.95 - n / 100) for n in range(1, 9)],
        "general": [candidato(f"g{n}", "01", n, 0.94 - n / 100) for n in range(1, 9)],
    }
    datos = DatosDeConsulta(patologias=("Diabetes",))

    def ids(**parametros):
        almacen = AlmacenFalso(por_alcance=por_alcance)
        p = Parametros(k_por_consulta=4, k_general=0, umbral=0.0, total=6, **parametros)
        return [f.fragment_id for f in recuperar(recuperador_falso(almacen=almacen, parametros=p), datos).fragments]

    con_cupo = ids(cupo_base=2)
    assert len(con_cupo) == 6
    assert sum(i.startswith("dm2") for i in con_cupo) == 4
    assert con_cupo[-2:] == ["g1", "g2"]
    # Sin reserva, se alternan todas: el primero de cada consulta y después el segundo.
    assert ids(cupo_base=None) == ["dm2-1", "g1", "dm2-2", "g2", "dm2-3", "g3"]


def test_sin_consultas_del_paciente_las_de_base_ocupan_todo_el_total():
    por_alcance = {"general": [candidato(f"g{n}", "01", n, 0.94 - n / 100) for n in range(1, 9)]}
    almacen = AlmacenFalso(por_alcance=por_alcance)
    p = Parametros(k_por_consulta=4, umbral=0.0, total=4, cupo_base=1)

    info = recuperar(recuperador_falso(almacen=almacen, parametros=p), DatosDeConsulta())

    assert [f.fragment_id for f in info.fragments] == ["g1", "g2", "g3", "g4"]


def test_corta_en_el_total_con_varias_patologias():
    recuperador = recuperador_falso(parametros=Parametros(k_por_consulta=4, total=3, umbral=0.0, cupo_base=0))

    info = recuperar(recuperador, DatosDeConsulta(patologias=("Diabetes", "Celiaquía")))

    assert len(info.fragments) == 3


def test_cada_fragmento_lleva_obra_pagina_seccion_y_oraciones():
    info = recuperar(recuperador_falso(), DatosDeConsulta(patologias=("Celiaquía",)))

    fragmento = next(f for f in info.fragments if f.fragment_id == "cel-1")
    assert (fragmento.document_id, fragmento.page, fragmento.year) == ("13", 43, 2016)
    assert fragmento.section == "Tratamiento"
    assert fragmento.title == "Guía de práctica clínica sobre enfermedad celíaca"
    assert fragmento.sentences == ["Primera oración.", "Segunda oración.", "Tercera oración."]
    assert info.embedding_model == "intfloat/multilingual-e5-small@614241f"


def test_reintenta_la_base_una_vez():
    almacen = AlmacenFalso(fallas=1)

    info = recuperar(recuperador_falso(almacen=almacen), DatosDeConsulta(patologias=("Celiaquía",)))

    assert info.status == "ok"


def test_si_la_base_falla_dos_veces_queda_unavailable_por_la_base():
    info = recuperar(recuperador_falso(almacen=AlmacenFalso(fallas=100)), DatosDeConsulta(patologias=("Celiaquía",)))

    assert (info.status, info.reason, info.fragments) == ("unavailable", "database", [])
    assert info.queries


def test_sin_url_de_la_base_queda_unavailable_sin_cargar_el_modelo():
    embeddings = EmbeddingsFalsos(falla=True)
    recuperador = recuperador_falso(embeddings=embeddings)
    recuperador.almacen = None

    info = recuperar(recuperador, DatosDeConsulta(patologias=("Celiaquía",)))

    assert (info.status, info.reason) == ("unavailable", "database")


def test_si_el_modelo_no_cargo_queda_unavailable_por_el_modelo():
    almacen = AlmacenFalso()

    info = recuperar(
        recuperador_falso(almacen=almacen, embeddings=EmbeddingsFalsos(falla=True)),
        DatosDeConsulta(patologias=("Celiaquía",)),
    )

    assert (info.status, info.reason) == ("unavailable", "model")
    assert almacen.busquedas == []


def test_si_pasa_el_tope_de_tiempo_queda_unavailable_por_timeout():
    recuperador = recuperador_falso(almacen=AlmacenFalso(demora=0.5), timeout_seconds=0.05)

    info = recuperar(recuperador, DatosDeConsulta(patologias=("Celiaquía",)))

    assert (info.status, info.reason) == ("unavailable", "timeout")
    assert info.duration_ms < 500


def test_deshabilitada_no_consulta():
    almacen = AlmacenFalso()

    info = recuperar(recuperador_falso(almacen=almacen, habilitado=False), DatosDeConsulta(patologias=("Celiaquía",)))

    assert (info.status, info.queries) == ("disabled", [])
    assert almacen.busquedas == []


# --- Estado y conexión --------------------------------------------------------------


def test_el_estado_informa_base_modelo_y_fragmentos():
    estado = asyncio.run(recuperador_falso().estado())

    assert (estado.enabled, estado.database, estado.model) == (True, "ok", "ok")
    assert (estado.corpus_version, estado.fragments) == ("corpus-prueba", 6)


def test_el_estado_informa_lo_que_no_esta_disponible():
    estado = asyncio.run(
        recuperador_falso(almacen=AlmacenFalso(fallas=1), embeddings=EmbeddingsFalsos(falla=True)).estado()
    )

    assert (estado.database, estado.model, estado.fragments) == ("unavailable", "unavailable", None)


def test_precargar_no_falla_aunque_la_base_no_responda(caplog):
    recuperador = recuperador_falso(almacen=AlmacenFalso(fallas=1))

    asyncio.run(recuperador.precargar())

    assert "rag no disponible al arrancar" in caplog.text


def test_la_url_usa_el_driver_asincronico_de_psycopg():
    assert url_asincronica("postgresql://u:p@postgres:5432/nutria_rag") == "postgresql+psycopg://u:p@postgres:5432/nutria_rag"
    assert url_asincronica("postgres://u:p@h/b") == "postgresql+psycopg://u:p@h/b"
