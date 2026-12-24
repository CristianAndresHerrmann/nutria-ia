"""Base del corpus del RAG, `nutria_rag` (T47; DA-55, punto 8): roles, aislamiento y
esquema, contra el Postgres del compose.

Marcador `integracion`: `pytest` suelto (y la CI) no las corre. Se corren con
`npm run test:ia:integracion` desde `nutria/`, que antes deja al día los roles y las
bases (`db:bases`). El compose les pasa las URL de los dos roles del corpus y el
nombre de la base operativa (`RAG_TEST_DB_OPERATIVA`), sin credenciales de ella.

Que el rol del backend no pueda conectarse a `nutria_rag` se prueba en nutria-backend
(`scripts/database-isolation.int.test.js`), con sus propias credenciales.
"""

import os
import re
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import errors

from app.rag import esquema

pytestmark = pytest.mark.integracion


def variable(nombre: str) -> str:
    valor = os.environ.get(nombre)
    if not valor:
        pytest.fail(f"Falta {nombre}: correr con `npm run test:ia:integracion` desde nutria/")
    return valor


def con_base(url: str, base: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{base}"))


@pytest.fixture(scope="module")
def ingesta_url() -> str:
    url = variable("RAG_INGEST_DATABASE_URL")
    esquema.aplicar(url)
    return url


@pytest.fixture
def lectura(ingesta_url):
    with psycopg.connect(variable("RAG_DATABASE_URL")) as conexion:
        yield conexion


@pytest.mark.parametrize("url_del_rol", ["RAG_DATABASE_URL", "RAG_INGEST_DATABASE_URL"])
def test_los_roles_del_corpus_no_se_conectan_a_la_base_operativa(url_del_rol):
    operativa = variable("RAG_TEST_DB_OPERATIVA")
    # "permission denied": la base existe y Postgres rechaza al rol. Una base
    # inexistente daría otro error y no probaría nada.
    with pytest.raises(psycopg.OperationalError, match=re.escape(f'permission denied for database "{operativa}"')):
        psycopg.connect(con_base(variable(url_del_rol), operativa))


def test_los_roles_del_corpus_no_administran_el_servidor(lectura):
    filas = lectura.execute(
        """
        SELECT rolname, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles
        WHERE rolname IN ('nutria_rag', 'nutria_rag_lectura') ORDER BY rolname
        """
    ).fetchall()
    assert filas == [("nutria_rag", False, False, False), ("nutria_rag_lectura", False, False, False)]


@pytest.mark.parametrize("tabla", ["documento", "fragmento"])
def test_el_rol_de_lectura_lee_el_corpus(lectura, tabla):
    assert lectura.execute(f"SELECT count(*) FROM {tabla}").fetchone()[0] >= 0


@pytest.mark.parametrize(
    "sentencia",
    [
        "INSERT INTO documento DEFAULT VALUES",
        "UPDATE documento SET titulo = titulo",
        "DELETE FROM documento",
        "TRUNCATE documento CASCADE",
        "INSERT INTO fragmento DEFAULT VALUES",
        "UPDATE fragmento SET texto = texto",
        "DELETE FROM fragmento",
        "TRUNCATE fragmento",
        "CREATE TABLE intrusa (id integer)",
    ],
)
def test_el_rol_de_lectura_no_escribe_aunque_pida_una_transaccion_de_escritura(lectura, sentencia):
    # READ WRITE explícito: así lo que se prueba son los permisos, no solo el modo de
    # solo lectura con el que arranca la sesión (que el rol puede cambiar).
    with pytest.raises(errors.InsufficientPrivilege), lectura.transaction():
        lectura.execute("SET TRANSACTION READ WRITE")
        lectura.execute(sentencia)


def test_la_sesion_del_rol_de_lectura_arranca_en_solo_lectura(lectura):
    assert lectura.execute("SHOW default_transaction_read_only").fetchone()[0] == "on"
    with pytest.raises(errors.ReadOnlySqlTransaction):
        lectura.execute("INSERT INTO documento DEFAULT VALUES")


def test_el_vector_es_de_384_dimensiones(lectura):
    tipo = lectura.execute(
        """
        SELECT format_type(atttypid, atttypmod) FROM pg_attribute
        WHERE attrelid = 'fragmento'::regclass AND attname = 'embedding'
        """
    ).fetchone()[0]
    assert tipo == "vector(384)"


def test_la_ingesta_carga_un_fragmento_con_su_tsvector(ingesta_url):
    vector = "[" + ",".join(["0.1"] * 384) + "]"
    with psycopg.connect(ingesta_url) as conexion, conexion.transaction(force_rollback=True):
        conexion.execute(
            """
            INSERT INTO documento (id, version_corpus, titulo, organismo, anio, idioma, alcance,
                                   licencia, url, url_pdf, sha256)
            VALUES ('prueba-t47', 'prueba', 'Guía de prueba', 'Organismo de prueba', 2026, 'es',
                    'general', 'CC BY 4.0', 'https://example.org', 'https://example.org/g.pdf',
                    repeat('0', 64))
            """
        )
        tsv = conexion.execute(
            """
            INSERT INTO fragmento (documento_id, version_corpus, alcance, pagina_pdf, metodo, texto,
                                   oraciones, texto_vectorizado, embedding, config_ts, modelo_embeddings)
            VALUES ('prueba-t47', 'prueba', 'general', 1, 'texto', 'Comer verduras todos los días.',
                    '["Comer verduras todos los días."]', 'Guía de prueba › Comer verduras todos los días.',
                    %s::vector, 'spanish', 'modelo-de-prueba')
            RETURNING tsv::text
            """,
            (vector,),
        ).fetchone()[0]
        assert "'verdur'" in tsv
        with pytest.raises(errors.DataException), conexion.transaction():
            conexion.execute(
                "UPDATE fragmento SET embedding = '[1,2,3]' WHERE documento_id = 'prueba-t47'"
            )


def test_aplicar_el_esquema_de_nuevo_no_cambia_nada(ingesta_url):
    assert esquema.aplicar(ingesta_url) == []
    with psycopg.connect(ingesta_url) as conexion:
        versiones = [v for (v,) in conexion.execute("SELECT version FROM esquema_version ORDER BY version")]
    assert versiones == [version for version, _ in esquema.archivos()]
