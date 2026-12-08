"""Aplica el esquema versionado de la base del corpus, `nutria_rag` (T47; DA-55, punto 8).

Uso, desde la raíz `nutria/`: `npm run rag:esquema`. En staging lo corre
deploy-staging.sh antes de cada despliegue.

Los archivos `sql/NNNN_*.sql` se aplican en orden, una sola vez cada uno, con el
rol dueño de la base (`RAG_INGEST_DATABASE_URL`). La tabla `esquema_version` registra
los aplicados: volver a correrlo no cambia nada. Cada archivo va en su transacción, y
un lock evita que dos corridas a la vez apliquen el mismo. Un archivo ya aplicado no
se edita: un cambio va en un archivo nuevo.

El esquema no es de Prisma: la base es de nutria-ia y el backend no se conecta a ella.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import psycopg

DIRECTORIO = Path(__file__).parent / "sql"
NOMBRE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
# Clave arbitraria del lock de sesión, propia de este script.
LOCK = 47_0001


def archivos(directorio: Path = DIRECTORIO) -> list[tuple[str, Path]]:
    """Los archivos del esquema, ordenados por versión. Un nombre fuera de formato o
    una versión repetida es un error, no un archivo que se saltea."""
    encontrados: dict[str, Path] = {}
    for ruta in sorted(directorio.glob("*.sql")):
        coincide = NOMBRE.match(ruta.name)
        if not coincide:
            raise ValueError(f"Nombre de archivo de esquema inválido: {ruta.name} (NNNN_descripcion.sql)")
        version = coincide.group(1)
        if version in encontrados:
            raise ValueError(f"Versión de esquema repetida: {version}")
        encontrados[version] = ruta
    return sorted(encontrados.items())


def aplicar(url: str, directorio: Path = DIRECTORIO) -> list[str]:
    """Aplica los archivos pendientes y devuelve sus versiones."""
    pendientes = archivos(directorio)
    aplicadas: list[str] = []
    with psycopg.connect(url, autocommit=True) as conexion:
        conexion.execute("SELECT pg_advisory_lock(%s)", (LOCK,))
        conexion.execute(
            """
            CREATE TABLE IF NOT EXISTS esquema_version (
                version     text PRIMARY KEY,
                archivo     text NOT NULL,
                aplicado_en timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        hechas = {fila[0] for fila in conexion.execute("SELECT version FROM esquema_version")}
        for version, ruta in pendientes:
            if version in hechas:
                continue
            with conexion.transaction():
                conexion.execute(ruta.read_text(encoding="utf-8"))
                conexion.execute(
                    "INSERT INTO esquema_version (version, archivo) VALUES (%s, %s)", (version, ruta.name)
                )
            aplicadas.append(version)
    return aplicadas


def main() -> int:
    url = os.environ.get("RAG_INGEST_DATABASE_URL")
    if not url:
        print("Falta RAG_INGEST_DATABASE_URL (la arma el compose desde nutria-backend/.env).", file=sys.stderr)
        return 2
    aplicadas = aplicar(url)
    if aplicadas:
        print(f"Esquema de nutria_rag: aplicadas {', '.join(aplicadas)}.")
    else:
        print("Esquema de nutria_rag al día.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
