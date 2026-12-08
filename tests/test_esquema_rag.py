"""Orden y nombres de los archivos del esquema de la base del corpus (T47). Sin base:
lo que toca Postgres está en `test_base_rag.py` (marcador `integracion`)."""

import pytest

from app.rag import esquema


def test_los_archivos_del_repo_tienen_versiones_correlativas():
    versiones = [version for version, _ in esquema.archivos()]
    assert versiones == [f"{n:04d}" for n in range(1, len(versiones) + 1)]


def test_los_archivos_se_ordenan_por_version(tmp_path):
    for nombre in ("0002_segundo.sql", "0010_decimo.sql", "0001_primero.sql"):
        (tmp_path / nombre).write_text("SELECT 1;", encoding="utf-8")
    assert [ruta.name for _, ruta in esquema.archivos(tmp_path)] == [
        "0001_primero.sql",
        "0002_segundo.sql",
        "0010_decimo.sql",
    ]


@pytest.mark.parametrize("nombres", [("1_corto.sql",), ("0001_Mayusculas.sql",), ("0001_a.sql", "0001_b.sql")])
def test_un_nombre_invalido_o_una_version_repetida_cortan(tmp_path, nombres):
    for nombre in nombres:
        (tmp_path / nombre).write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(ValueError):
        esquema.archivos(tmp_path)
