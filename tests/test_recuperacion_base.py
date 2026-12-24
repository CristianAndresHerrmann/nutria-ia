"""Recuperación contra `nutria_rag` (T49; DA-55, puntos 4, 6 y 8): `PGVectorStore` sobre
la tabla `fragmento`, con el rol de solo lectura y sin crear nada.

Marcador `integracion`: se corren con `npm run test:ia:integracion` desde `nutria/`. Las
que necesitan el corpus ingerido (`npm run rag:ingesta`) se saltean sin él, y las que
necesitan el modelo, sin el modelo.
"""

import asyncio
import os

import numpy as np
import pytest

from app.rag.embeddings import DIMENSIONES, DIRECTORIO_MODELO, E5Embeddings
from app.services.recuperacion import DatosDeConsulta, Recuperador
from app.services.recuperacion.almacen import AlmacenPG, Busqueda

pytestmark = pytest.mark.integracion

TABLAS = "SELECT count(*) AS n FROM information_schema.tables WHERE table_schema = 'public'"


def url_lectura() -> str:
    url = os.environ.get("RAG_DATABASE_URL")
    if not url:
        pytest.fail("Falta RAG_DATABASE_URL: correr con `npm run test:ia:integracion` desde nutria/")
    return url


async def _con_almacen(funcion):
    almacen = AlmacenPG(url_lectura(), E5Embeddings())
    try:
        return await funcion(almacen)
    finally:
        await almacen.cerrar()


def correr(funcion):
    return asyncio.run(_con_almacen(funcion))


def test_abre_fragmento_con_el_rol_de_lectura_sin_crear_tablas():
    from sqlalchemy import text

    async def probar(almacen):
        async with almacen._engine.connect() as conexion:
            antes = (await conexion.execute(text(TABLAS))).scalar_one()
        await almacen._abrir()
        async with almacen._engine.connect() as conexion:
            despues = (await conexion.execute(text(TABLAS))).scalar_one()
            usuario = (await conexion.execute(text("SELECT current_user"))).scalar_one()
        return antes, despues, usuario

    antes, despues, usuario = correr(probar)

    assert antes == despues
    assert usuario == "nutria_rag_lectura"


def test_con_el_corpus_ingerido_devuelve_fragmentos_con_metadatos_y_oraciones():
    async def probar(almacen):
        estado = await almacen.estado()
        if not estado.fragmentos:
            return estado, [], {}, []
        vector = np.full(DIMENSIONES, 1 / np.sqrt(DIMENSIONES)).tolist()
        candidatos = await almacen.buscar(vector, "", ("diabetes", "general"), Busqueda(k=4, fetch_k=20, lambda_mult=0.7))
        hibridos = await almacen.buscar(
            vector, "comidas diarias", ("diabetes",), Busqueda(k=4, fetch_k=20, lambda_mult=0.7, hibrida=True)
        )
        documentos = await almacen.documentos({c.documento_id for c in candidatos})
        return estado, candidatos, documentos, hibridos

    estado, candidatos, documentos, hibridos = correr(probar)
    if not estado.fragmentos:
        pytest.skip("nutria_rag sin fragmentos: correr `npm run rag:ingesta`")

    assert len(candidatos) == 4
    assert [c.similitud for c in candidatos] == sorted((c.similitud for c in candidatos), reverse=True)
    for c in candidatos:
        assert c.version_corpus == estado.version
        assert c.pagina_pdf >= 1
        assert c.oraciones and all(isinstance(o, str) for o in c.oraciones)
        assert documentos[c.documento_id].titulo
    # Las dos búsquedas traen la sección de la guía, que la v12 muestra en el prompt.
    assert all(c.seccion is None or isinstance(c.seccion, str) for c in candidatos + hibridos)
    assert any(c.seccion for c in candidatos) and any(c.seccion for c in hibridos)


@pytest.mark.skipif(not (DIRECTORIO_MODELO / "model.onnx").is_file(), reason="Sin el modelo de embeddings")
def test_recupera_de_la_guia_de_la_patologia_y_de_las_generales():
    async def probar(almacen):
        if not (await almacen.estado()).fragmentos:
            return None
        recuperador = Recuperador(almacen, almacen._embeddings, habilitado=True, timeout_seconds=30)
        return await recuperador.recuperar(DatosDeConsulta(patologias=("Diabetes",)))

    info = correr(probar)
    if info is None:
        pytest.skip("nutria_rag sin fragmentos: correr `npm run rag:ingesta`")

    assert info.status == "ok"
    assert 1 <= len(info.fragments) <= 10
    documentos = {f.document_id for f in info.fragments}
    assert "08" in documentos
    # DM2 y los generales (GAPA, su Manual y los de la OMS y la FAO).
    assert documentos <= {"08", "01", "02", "05", "06", "07"}
