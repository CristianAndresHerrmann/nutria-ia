"""Recuperación del RAG (T49; DA-55). Ver `recuperador.py`."""

from app.config import Settings, get_settings
from app.rag.embeddings import E5Embeddings
from app.services.recuperacion.almacen import AlmacenPG
from app.services.recuperacion.consultas import (
    DatosDeConsulta,
    Restriccion,
    desde_solicitud_de_plan,
)
from app.services.recuperacion.recuperador import EstadoRag, Parametros, Recuperador

__all__ = [
    "DatosDeConsulta",
    "EstadoRag",
    "Parametros",
    "Recuperador",
    "Restriccion",
    "construir",
    "desde_solicitud_de_plan",
    "get_recuperador",
]


def construir(settings: Settings) -> Recuperador:
    embeddings = E5Embeddings()
    almacen = AlmacenPG(settings.rag_database_url, embeddings) if settings.rag_database_url else None
    return Recuperador(
        almacen,
        embeddings,
        habilitado=settings.rag_enabled,
        timeout_seconds=settings.rag_timeout_seconds,
    )


# Como el proveedor, se arma al importar; la conexión y el modelo se cargan en el
# arranque (`precargar`) o en el primer uso.
_recuperador = construir(get_settings())


def get_recuperador() -> Recuperador:
    return _recuperador
