"""Recuperación del RAG (T49; DA-55, puntos 4 y 5), sin base ni modelo: almacén y
embeddings falsos de conftest.py."""

import asyncio
import copy

import pytest
from conftest import AlmacenFalso, EmbeddingsFalsos, candidato, recuperador_falso

from app.schemas.plan_proposal import (
    PLAN_PROPOSAL_REQUEST_EXAMPLE,
    GoalCategory,
    MealType,
    PlanProposalRequest,
)
from app.services.recuperacion import (
    DatosDeConsulta,
    Parametros,
    desde_solicitud_de_plan,
)
from app.services.recuperacion.almacen import url_asincronica
from app.services.recuperacion.consultas import alcances_de_patologia, armar, normalizar


def recuperar(recuperador, datos):
    return asyncio.run(recuperador.recuperar(datos))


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


def test_bajar_de_peso_consulta_y_otro_objetivo_no():
    con_objetivo = armar(DatosDeConsulta(goal_category=GoalCategory.LOSE_WEIGHT))
    assert len(con_objetivo) == 3
    assert {c.alcances for c in con_objetivo} == {("lose_weight", "general")}
    assert armar(DatosDeConsulta(goal_category=GoalCategory.OTHER)) == []


def test_una_patologia_desconocida_busca_en_todo_el_corpus():
    consultas = armar(DatosDeConsulta(patologias=("Gota",)))

    assert [c.alcances for c in consultas] == [None, None, None]
    assert all("una persona con gota" in c.texto for c in consultas)


def test_las_consultas_nombran_las_comidas_pedidas_y_son_fijas():
    consultas = armar(DatosDeConsulta(patologias=("Diabetes",), meal_types=(MealType.dinner, MealType.breakfast)))

    assert [c.texto for c in consultas] == [
        "alimentos que conviene priorizar en el desayuno y cena de una persona con diabetes",
        "alimentos y bebidas que conviene limitar o evitar en la alimentación de una persona con diabetes",
        "cómo distribuir los alimentos entre el desayuno y cena de una persona con diabetes",
    ]


def test_una_patologia_repetida_consulta_una_vez_y_hay_un_tope():
    repetidas = armar(DatosDeConsulta(patologias=("Diabetes", "diabetes", "DIABETES")))
    muchas = armar(DatosDeConsulta(patologias=tuple(f"Patología {n}" for n in range(10))))

    assert len(repetidas) == 3
    assert len(muchas) == 3 * 5


# --- La consulta solo lleva datos estructurados (RNF-07) ----------------------------


def test_la_consulta_no_lleva_datos_personales_ni_texto_libre_del_contexto():
    body = copy.deepcopy(PLAN_PROPOSAL_REQUEST_EXAMPLE)
    sensibles = {
        "goal": "Bajar de peso para el casamiento de Ana Pérez, 351-555-1234",
        "conditions": [
            {"type": "pathology", "name": "Diabetes"},
            {"type": "allergy", "name": "Maní de Ana Pérez"},
            {"type": "intolerance", "name": "Leche"},
            {"type": "rejection", "name": "Hígado"},
            {"type": "preference", "name": "ana.perez@example.com"},
        ],
        "cooking": {"cooking_time": "Cocina su madre, María Gómez", "home_equipment": "Horno de Lucía",
                    "usual_shopping_place": "Almacén de la calle Sarmiento 1234"},
        "outside_home": {"meals_outside_home": "Comedor de la empresa Acme", "outside_equipment": "Heladera"},
        "work": {"occupation": "Enfermera del Hospital Italiano", "work_context": "Turnos rotativos"},
        "habits": {"physical_activity": "Camina con Juan", "smoking": "Fuma desde 2010"},
        "goal_category": "lose_weight",
    }
    body.update(sensibles)
    request = PlanProposalRequest.model_validate(body)
    almacen = AlmacenFalso()
    embeddings = EmbeddingsFalsos()

    info = recuperar(recuperador_falso(almacen=almacen, embeddings=embeddings), desde_solicitud_de_plan(request))

    textos = info.queries + embeddings.consultas + [busqueda[0] for busqueda in almacen.busquedas]
    assert textos
    prohibidos = ["Ana", "Pérez", "351", "@", "María", "Lucía", "Sarmiento", "Acme", "Hospital", "Juan", "2010",
                  "casamiento", "Maní", "Leche", "Hígado", "Heladera", "Turnos", "Enfermera"]
    for texto in textos:
        for dato in prohibidos:
            assert dato not in texto, f"{dato!r} llegó a la consulta: {texto!r}"
    assert {texto for texto in info.queries} == {c.texto for c in armar(
        DatosDeConsulta(patologias=("Diabetes",), goal_category=GoalCategory.LOSE_WEIGHT, meal_types=tuple(request.meal_types))
    )}


def test_de_la_solicitud_toma_solo_patologias_objetivo_y_comidas():
    body = copy.deepcopy(PLAN_PROPOSAL_REQUEST_EXAMPLE)
    body["goal_category"] = "other"
    datos = desde_solicitud_de_plan(PlanProposalRequest.model_validate(body))

    assert datos == DatosDeConsulta(
        patologias=("Celiaquía",), goal_category=GoalCategory.OTHER, meal_types=tuple(body["meal_types"])
    )


# --- Recuperación -------------------------------------------------------------------


def test_sin_nada_que_consultar_es_empty_sin_tocar_la_base():
    almacen = AlmacenFalso()

    info = recuperar(recuperador_falso(almacen=almacen), DatosDeConsulta(goal_category=GoalCategory.OTHER))

    assert (info.status, info.reason, info.queries, info.fragments) == ("empty", None, [], [])
    assert almacen.busquedas == []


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

    assert {(alcances, k) for _, alcances, k in almacen.busquedas} == {(("diabetes",), 3), (("general",), 1)}
    assert {f.document_id for f in info.fragments} == {"08", "01"}


def test_sin_reparto_busca_en_la_guia_y_los_generales_juntos():
    almacen = AlmacenFalso()

    recuperar(
        recuperador_falso(almacen=almacen, parametros=Parametros(k_general=None, umbral=0.0)),
        DatosDeConsulta(patologias=("Diabetes",)),
    )

    assert {alcances for _, alcances, _ in almacen.busquedas} == {("diabetes", "general")}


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


def test_corta_en_el_total_con_varias_patologias():
    recuperador = recuperador_falso(parametros=Parametros(k_por_consulta=4, total=3, umbral=0.0))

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
