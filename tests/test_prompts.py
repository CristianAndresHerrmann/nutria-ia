import hashlib

import pytest

from app.prompts import (
    NO_FRAGMENTS,
    PLAN_PROPOSAL_TEMPLATE_VERSION,
    TEMPLATES_DIR,
    load_template,
    render_plan_prompt,
    require_template,
    uses_fragments,
)
from app.schemas.plan_proposal import PLAN_PROPOSAL_REQUEST_EXAMPLE, PlanProposalRequest
from app.schemas.recuperacion import RetrievedFragment

# Hash de cada versión publicada. Si este test falla porque cambió el texto de una
# plantilla, el cambio va en una versión nueva (un archivo nuevo) y se agrega acá; la
# versión anterior no se toca, para que cada generación registrada siga apuntando al
# texto que la produjo.
TEMPLATE_HASHES = {
    "plan_proposal_v1": "198b65d6e82951aa2c6e24c9d5de64023d20062ef1ddcff1ef93aac3fab0ed01",
    # Salida más corta, para medir el tiempo (T41). No es la vigente.
    "plan_proposal_v2": "86c86b16bcdb920257ac9815018979a7087374f9efa67cb2361bba0911c301d6",
    # La v1 con el objetivo del paciente. No es la vigente.
    "plan_proposal_v3": "c424d5bcb820c82b13195ae6b76a11f3cd414410aa7935e96c864b4fb05733d5",
    # La v3 con la variante para una intolerancia, la fruta de postre y sin repetir el texto de uso (DA-43).
    "plan_proposal_v4": "f5d2f1e9f2e4360e3551ed4753b42cae3e066dc995e77ca0bbff877046c658f6",
    # La v4 con la comida comprada armada con el catálogo y sin repetir recetas (T59).
    "plan_proposal_v5": "be4a89c8e7c0069a5b8c36613c5bcca33866c503fa35cb1ad801577283ff69a3",
    # La v5 con la fruta fresca de postre como ítem en almuerzo y cena, no como sugerencia (DA-46).
    "plan_proposal_v6": "ee91dde2d55f022a0376f4aee6fbe8866962d8edabf7bdf6089500faeb6a68d2",
    # La v6 con la composición esperada, las categorías de los grupos y los ingredientes de las recetas (T60, DA-47).
    "plan_proposal_v7": "decee717779e224dba28f00a99944a5f336d86aec76bbd5ad90fd79a51ab7728",
    # La v7 con los minutos por día para cocinar como dato a ponderar (T62, DA-48). No es la vigente.
    "plan_proposal_v8": "57021b50c1603739e6c8fb2c80ae42a6f2336a4328e75a1846518e54d7a67dc4",
    # La v8 con el tiempo de la receta como referencia, no como límite (DA-50). No es la vigente.
    "plan_proposal_v9": "92656c2c816d8ea8054b1ce160d8ff518586a48b69cb9006124b6c9432f8a20f",
    # La v9 con la bibliografía recuperada y las afirmaciones clínicas citadas (T49, DA-55). No es la vigente.
    "plan_proposal_v10": "d94e3678dbc1914274376bbed03a7e5c8b05c266815202cb0681ad0cc0116b23",
    # La v10 sin textos vacíos cuando no hay fragmentos y sin marcas de cita en los textos (T51, DA-59). No es la vigente.
    "plan_proposal_v11": "1a61d87adca2bce9c8562309a46d95dc51c8db29b49a0f7189b9b9c49d6cf5f1",
    # La v11 con la sección de cada fragmento y sin indicaciones para un grupo que el contexto no confirma (T51). No es la vigente.
    "plan_proposal_v12": "b4d1b55618c7aba9b33c6cc822147bd42b0bef0b07e103ac4ec658dfa884decd",
    # La v12 con una fruta fresca como ítem en cada opción del desayuno que no la tenga (T51, PA-GEN-11). No es la vigente.
    "plan_proposal_v13": "3c46231cde088143f406a94a95f92136788b9611f179d4a737f5e84d3f6b1dcf",
    # La v13 con cada comida armada con los grupos que un fragmento dice que lleva (T51). Medida, no se adopta.
    "plan_proposal_v14": "fdc0d4f0e46f50b491340605788881e2e62f7a9c698ca2cc94e7278777689248",
    # La v13 con al menos una recomendación de alimentación citada si hay un fragmento pertinente (T83). No es la vigente.
    "plan_proposal_v15": "f61726196b5674921adabf37cc3c083b5af311461ea91d5e54a6b6d97882aae7",
    # La v15 con textos que no dicen de dónde sale la información (T83). No es la vigente.
    "plan_proposal_v16": "ac3263b48d2972c586adb8895b86b03c3dd1f025b4f178d09f47dbff3b573415",
    # La v16 con al menos 3 opciones por comida (T84, DA-72). La vigente.
    "plan_proposal_v17": "6bd43bc00c721b36d8b068a20b1b0ffebaabe5e0899758960dade8cbe535633e",
    # La primera de la generación de recetas (T69, DA-70).
    "recipe_proposal_v1": "c15bf8d92d6ce48e599dcc12ea236ff4bc74e79d056b115228d63d2ede61a90d",
}


def test_ninguna_plantilla_cambio_sin_cambiar_de_version():
    versions = sorted(path.stem for path in TEMPLATES_DIR.glob("*.txt"))

    assert versions == sorted(TEMPLATE_HASHES)
    for version in versions:
        digest = hashlib.sha256(load_template(version).encode("utf-8")).hexdigest()
        assert digest == TEMPLATE_HASHES[version], f"{version} cambió: crear una versión nueva"


def test_la_version_vigente_existe():
    assert PLAN_PROPOSAL_TEMPLATE_VERSION in TEMPLATE_HASHES


def test_una_plantilla_no_publicada_no_se_puede_elegir():
    assert require_template("plan_proposal_v2") == "plan_proposal_v2"
    with pytest.raises(ValueError, match="AI_PLAN_TEMPLATE"):
        require_template("plan_proposal_v99")


def test_el_prompt_usa_la_version_pedida():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    assert render_plan_prompt(request) != render_plan_prompt(request, "plan_proposal_v2")
    assert "2 o 3 opciones" in render_plan_prompt(request, "plan_proposal_v2")


def test_la_vigente_pide_orientar_la_propuesta_al_objetivo_y_lleva_el_objetivo_en_el_contexto():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request)

    assert PLAN_PROPOSAL_TEMPLATE_VERSION == "plan_proposal_v17"
    assert 'Si figura "goal"' in prompt
    assert '"goal": "Ordenar las comidas de la semana"' in prompt


def test_el_prompt_incluye_el_contexto_de_la_solicitud():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request)

    assert request.model_dump_json(indent=2) in prompt
    assert "$context" not in prompt


def test_la_vigente_pide_la_variante_para_una_intolerancia_y_la_fruta_de_postre_sin_repetir_el_texto_de_uso():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request)

    assert '"Leche deslactosada" frente a una intolerancia a "Leche"' in prompt
    assert "No lo hagas ante una alergia ni un rechazo." in prompt
    assert "fruta fresca de postre" in prompt
    assert "el plan ya incluye ese texto" in prompt


def test_la_vigente_pide_armar_la_comida_comprada_con_el_catalogo_y_no_repetir_recetas():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request)

    assert 'Si el paciente compra comida hecha o come en un lugar donde no elige el menú' in prompt
    assert 'no lo escribas como "free_text"' in prompt
    assert '"Se puede comprar hecho"' in prompt
    assert "No uses la misma receta en más de una opción de la propuesta" in prompt


def test_la_vigente_pide_la_fruta_de_postre_como_item_y_no_como_sugerencia():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request)

    assert "En cada opción del almuerzo y de la cena, sumá como ítem una fruta fresca de postre" in prompt
    assert "ni si una condición del paciente alcanza a las frutas" in prompt
    assert 'sugerí en "general_recommendations" sumar una fruta' not in prompt


def test_la_vigente_explica_la_composicion_esperada_las_categorias_de_los_grupos_y_los_ingredientes():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request)

    assert '"expected_composition" indica qué categorías tiene que cubrir cada opción' in prompt
    assert "Un grupo que no tiene una categoría no la cubre" in prompt
    assert 'Elegí las recetas por sus "ingredients"' in prompt
    assert '"expected_composition": {' in prompt


def test_la_vigente_toma_el_tiempo_de_la_receta_como_referencia_y_no_como_limite():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request)

    assert 'El "time_minutes" de una receta es una referencia de la receta, no un límite' in prompt
    assert 'preferí recetas cuyo "time_minutes" no lo supere' not in prompt
    assert "el tiempo que tiene" not in prompt
    assert '"minutes_per_day": 30' in prompt


FRAGMENT = RetrievedFragment(
    code="F1", fragment_id="id-1", document_id="08", title="Guía DM2", organization="Ministerio de Salud de la Nación",
    year=2019, page=251, url="https://ejemplo.org", score=0.9,
    sentences=["Realizar 4 comidas diarias.", "Evitar\nlos jugos."],
)


def test_la_vigente_lleva_la_bibliografia_numerada_antes_del_contexto():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request, fragments=[FRAGMENT])

    assert "F1 · Guía DM2 (Ministerio de Salud de la Nación, 2019), p. 251" in prompt
    assert "F1.1 Realizar 4 comidas diarias." in prompt
    assert "F1.2 Evitar los jugos." in prompt
    assert prompt.index("F1.1") < prompt.index("Contexto del paciente")
    assert "$fragments" not in prompt


def test_la_vigente_limita_lo_clinico_a_dos_textos_con_cita():
    prompt = render_plan_prompt(PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE))

    assert 'solo pueden ir en "situational_diagnosis" y en "contextual_recommendations"' in prompt
    assert "Si la bibliografía dice que no hay fragmentos" in prompt
    assert "manda el contexto" in prompt
    assert '"citations": [' in prompt
    assert NO_FRAGMENTS in prompt


def test_la_v11_pide_textos_sin_vaciar_y_sin_marcas_de_cita():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    prompt = render_plan_prompt(request, "plan_proposal_v11")

    assert uses_fragments("plan_proposal_v11")
    assert "Ningún texto queda vacío, haya fragmentos o no." in prompt
    assert 'marcas de cita como "[citation]"' in prompt
    assert NO_FRAGMENTS in prompt


SECTIONED = FRAGMENT.model_copy(
    update={"page": 254, "section": "Consideraciones especiales para personas con DM2\nque reciben insulina"}
)
UNSECTIONED = FRAGMENT.model_copy(update={"code": "F2"})


def test_la_v12_muestra_la_seccion_de_cada_fragmento_y_la_v11_no():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    v12 = render_plan_prompt(request, "plan_proposal_v12", [SECTIONED, UNSECTIONED])
    v11 = render_plan_prompt(request, "plan_proposal_v11", [SECTIONED, UNSECTIONED])

    assert uses_fragments("plan_proposal_v12")
    assert (
        "F1 · Guía DM2 (Ministerio de Salud de la Nación, 2019), p. 254 · "
        "Sección: Consideraciones especiales para personas con DM2 que reciben insulina\n"
    ) in v12
    # Un fragmento sin sección lleva el encabezado de antes.
    assert "F2 · Guía DM2 (Ministerio de Salud de la Nación, 2019), p. 251\n" in v12
    assert "limitan una indicación a un grupo de personas" in v12
    assert "$fragments" not in v12
    assert "Sección:" not in v11
    assert "F1 · Guía DM2 (Ministerio de Salud de la Nación, 2019), p. 254\n" in v11


def test_la_v12_sin_fragmentos_lo_dice_como_las_anteriores():
    prompt = render_plan_prompt(PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE), "plan_proposal_v12")

    assert NO_FRAGMENTS in prompt
    assert "Ningún texto queda vacío, haya fragmentos o no." in prompt


def test_la_v13_suma_la_fruta_del_desayuno_con_las_excepciones_del_postre():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    v13 = render_plan_prompt(request, "plan_proposal_v13", [SECTIONED])
    v12 = render_plan_prompt(request, "plan_proposal_v12", [SECTIONED])

    assert uses_fragments("plan_proposal_v13")
    assert "Lo mismo en cada opción del desayuno: sumá una fruta fresca como ítem, con las mismas excepciones." in v13
    assert 'Si la opción es una receta, sus "ingredients" dicen si ya tiene fruta.' in v13
    assert "En cada opción del almuerzo y de la cena, sumá como ítem una fruta fresca de postre" in v13
    assert "Sección: Consideraciones especiales" in v13
    assert "opción del desayuno" not in v12


def test_la_v14_arma_cada_comida_con_los_grupos_que_dice_un_fragmento_salvo_lo_optativo():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    v14 = render_plan_prompt(request, "plan_proposal_v14", [SECTIONED])
    v13 = render_plan_prompt(request, "plan_proposal_v13", [SECTIONED])

    assert uses_fragments("plan_proposal_v14")
    assert "Si un fragmento dice qué grupos de alimentos lleva una comida" in v14
    assert "armá cada opción de esa comida con todos esos grupos" in v14
    assert 'Lo que el fragmento presenta como optativo ("se pueden incluir") no hace falta sumarlo.' in v14
    assert "Lo mismo en cada opción del desayuno" in v14
    assert "qué grupos de alimentos lleva una comida" not in v13


def test_la_v15_pide_una_recomendacion_citada_si_hay_un_fragmento_pertinente_sin_forzarla():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    v15 = render_plan_prompt(request, "plan_proposal_v15", [SECTIONED])
    v13 = render_plan_prompt(request, "plan_proposal_v13", [SECTIONED])

    assert uses_fragments("plan_proposal_v15")
    assert '"contextual_recommendations" incluye al menos una recomendación de alimentación' in v15
    assert "Buscá primero en la guía que trata su patología" in v15
    assert "Si ninguno es pertinente, no cites: no fuerces una cita." in v15
    # Sin fragmentos sigue valiendo la regla de la v11, y la v15 no hereda la de la v14.
    assert "Ningún texto queda vacío, haya fragmentos o no." in v15
    assert "Si la bibliografía dice que no hay fragmentos" in v15
    assert "qué grupos de alimentos lleva una comida" not in v15
    assert "incluye al menos una recomendación de alimentación" not in v13


def test_la_v16_pide_textos_que_no_dicen_de_donde_sale_la_informacion():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    v16 = render_plan_prompt(request, "plan_proposal_v16", [SECTIONED])
    v15 = render_plan_prompt(request, "plan_proposal_v15", [SECTIONED])

    assert uses_fragments("plan_proposal_v16")
    assert "ni dice de dónde sale la información" in v16
    assert '"Querés bajar de peso", no "Tu objetivo registrado es bajar de peso"' in v16
    assert 'La fuente va solo en "citations".' in v16
    # La v15 le daba al modelo la palabra que los textos repetían.
    assert "es el objetivo que la persona nutricionista registró" in v15
    assert "es el objetivo que la persona nutricionista registró" not in v16
    # Lo que sumó la v15 sigue.
    assert "incluye al menos una recomendación de alimentación" in v16


def test_la_v17_pide_al_menos_3_opciones_por_comida_sin_repetirlas():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    v17 = render_plan_prompt(request, "plan_proposal_v17", [SECTIONED])
    v16 = render_plan_prompt(request, "plan_proposal_v16", [SECTIONED])

    assert uses_fragments("plan_proposal_v17")
    assert "con al menos 3 opciones intercambiables para cada una" in v17
    assert "Dos opciones tampoco pueden tener los mismos ítems." in v17
    assert "al menos 3 opciones" not in v16
    # Es el único cambio frente a la v16: las demás reglas quedan iguales.
    changed = [line for line in v17.splitlines() if line not in v16.splitlines()]
    assert [line[:3] for line in changed] == ["Con", "14."]


def test_solo_la_v10_lleva_bibliografia_y_la_v9_queda_igual():
    request = PlanProposalRequest.model_validate(PLAN_PROPOSAL_REQUEST_EXAMPLE)

    assert uses_fragments("plan_proposal_v10")
    assert not uses_fragments("plan_proposal_v9")
    assert render_plan_prompt(request, "plan_proposal_v9", [FRAGMENT]) == render_plan_prompt(request, "plan_proposal_v9")
    assert "No hagas afirmaciones clínicas en ningún texto" in render_plan_prompt(request, "plan_proposal_v9")
