"""Contrato del modelo de embeddings (T48; DA-55, punto 7; estrategia de pruebas, fila
"Embeddings"): 384 dimensiones, la de la columna `vector(384)`, y el mismo vector para
el mismo texto. Una dimensión distinta rompe la búsqueda sin un error claro.

Usa el modelo real, que trae la imagen (`npm run test:ia`). La CI corre pytest fuera
de Docker, sin el modelo: ahí estas pruebas se saltean, y el modelo lo verifica el
build de la imagen (SHA-256 en el Dockerfile).
"""

import numpy as np
import pytest

from app.rag.embeddings import DIMENSIONES, DIRECTORIO_MODELO, E5Embeddings

pytestmark = pytest.mark.skipif(
    not (DIRECTORIO_MODELO / "model.onnx").is_file(),
    reason=f"Sin el modelo en {DIRECTORIO_MODELO}: correr con `npm run test:ia` desde nutria/",
)

TEXTO = "Se recomienda consumir cinco porciones de frutas y verduras por día."


@pytest.fixture(scope="module")
def modelo() -> E5Embeddings:
    return E5Embeddings()


def test_los_vectores_tienen_384_dimensiones(modelo):
    assert DIMENSIONES == 384
    documentos = modelo.embed_documents([TEXTO, "Reducir el consumo de sal."])
    assert [len(v) for v in documentos] == [384, 384]
    assert len(modelo.embed_query(TEXTO)) == 384


def test_el_mismo_texto_da_el_mismo_vector(modelo):
    solo = modelo.embed_documents([TEXTO])[0]
    np.testing.assert_allclose(modelo.embed_documents([TEXTO])[0], solo, atol=1e-6)
    # En un lote con textos más cortos y más largos: el relleno no cambia el vector.
    en_lote = modelo.embed_documents(["Agua.", TEXTO, " ".join([TEXTO] * 4)])[1]
    np.testing.assert_allclose(en_lote, solo, atol=1e-5)


def test_los_vectores_estan_normalizados(modelo):
    for vector in modelo.embed_documents([TEXTO, "Hydration matters."]):
        assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-5)


def test_consulta_y_pasaje_llevan_prefijos_distintos(modelo):
    pasaje = np.array(modelo.embed_documents([TEXTO])[0])
    consulta = np.array(modelo.embed_query(TEXTO))
    assert not np.allclose(pasaje, consulta)


def test_un_texto_relacionado_queda_mas_cerca_que_uno_ajeno(modelo):
    consulta = np.array(modelo.embed_query("¿Cuánta sal se puede comer por día con hipertensión?"))
    sal, futbol = (np.array(v) for v in modelo.embed_documents([
        "Las personas con hipertensión deben limitar el sodio a menos de 2 g por día.",
        "El partido de fútbol terminó empatado en el segundo tiempo.",
    ]))
    assert consulta @ sal > consulta @ futbol
