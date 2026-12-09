"""Dobles de la recuperación del RAG para las pruebas sin base ni modelo (la CI no tiene
ninguno de los dos).

Toda prueba que pasa por la app usa un `Recuperador` real sobre un almacén y unos
embeddings falsos: así la recuperación nunca toca `nutria_rag` ni carga el modelo,
aunque el contenedor de pruebas tenga `RAG_DATABASE_URL`.
"""

from __future__ import annotations

import asyncio
import hashlib

import numpy as np
import pytest
from langchain_core.embeddings import Embeddings

from app.main import app
from app.services.recuperacion import Recuperador, get_recuperador
from app.services.recuperacion.almacen import (
    Busqueda,
    Candidato,
    Documento,
    EstadoCorpus,
)


class EmbeddingsFalsos(Embeddings):
    """Un vector unitario por texto, determinístico. `falla` simula un modelo que no cargó."""

    def __init__(self, falla: bool = False):
        self.falla = falla
        self.consultas: list[str] = []

    def _vector(self, texto: str) -> list[float]:
        semilla = int.from_bytes(hashlib.sha256(texto.encode()).digest()[:8], "big")
        vector = np.random.default_rng(semilla).standard_normal(8)
        return (vector / np.linalg.norm(vector)).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        if self.falla:
            raise FileNotFoundError("Falta model.onnx")
        self.consultas.append(text)
        return self._vector(text)


DOCUMENTOS = {
    "01": Documento("01", "Guías Alimentarias para la Población Argentina", "Ministerio de Salud de la Nación", 2016, "https://ejemplo.org/gapa"),
    "13": Documento("13", "Guía de práctica clínica sobre enfermedad celíaca", "Ministerio de Salud de la Nación", 2016, "https://ejemplo.org/cel"),
    "08": Documento("08", "Guía de Práctica Clínica Nacional sobre Diabetes Mellitus Tipo 2", "Ministerio de Salud de la Nación", 2019, "https://ejemplo.org/dm2"),
}


def candidato(
    id_: str, documento: str = "13", pagina: int = 43, similitud: float = 0.9, oraciones=None, seccion="Tratamiento"
) -> Candidato:
    return Candidato(
        fragment_id=id_,
        documento_id=documento,
        pagina_pdf=pagina,
        oraciones=tuple(oraciones or ("Primera oración.", "Segunda oración.", "Tercera oración.")),
        version_corpus="corpus-prueba",
        similitud=similitud,
        seccion=seccion,
    )


# Lo que trae cada alcance, ya ordenado por similitud.
POR_ALCANCE = {
    "celiaquia": [candidato("cel-1", "13", 43, 0.91), candidato("cel-2", "13", 44, 0.90)],
    "diabetes": [candidato("dm2-1", "08", 251, 0.92), candidato("dm2-2", "08", 252, 0.89)],
    "general": [candidato("gen-1", "01", 26, 0.905), candidato("gen-2", "01", 27, 0.885)],
}


class AlmacenFalso:
    """Devuelve los candidatos de los alcances pedidos. Registra cada búsqueda, y puede
    fallar las primeras `fallas` búsquedas (no intentos: un intento hace una o dos por
    consulta) o demorar."""

    def __init__(self, por_alcance=None, fallas: int = 0, demora: float = 0):
        self.por_alcance = POR_ALCANCE if por_alcance is None else por_alcance
        self.fallas = fallas
        self.demora = demora
        self.busquedas: list[tuple[str, tuple[str, ...] | None, int]] = []
        self.cerrado = False

    async def buscar(self, vector, texto, alcances, busqueda: Busqueda) -> list[Candidato]:
        if self.demora:
            await asyncio.sleep(self.demora)
        if self.fallas:
            self.fallas -= 1
            raise ConnectionError("la base no responde")
        self.busquedas.append((texto, alcances, busqueda.k))
        claves = self.por_alcance if alcances is None else [a for a in alcances if a in self.por_alcance]
        encontrados = [c for clave in claves for c in self.por_alcance[clave]]
        return sorted(encontrados, key=lambda c: c.similitud, reverse=True)[: busqueda.k]

    async def documentos(self, ids):
        return {i: DOCUMENTOS[i] for i in ids if i in DOCUMENTOS}

    async def estado(self) -> EstadoCorpus:
        if self.fallas:
            raise ConnectionError("la base no responde")
        return EstadoCorpus("corpus-prueba", sum(len(v) for v in self.por_alcance.values()))

    async def cerrar(self) -> None:
        self.cerrado = True


def recuperador_falso(**kwargs) -> Recuperador:
    almacen = kwargs.pop("almacen", None) or AlmacenFalso()
    embeddings = kwargs.pop("embeddings", None) or EmbeddingsFalsos()
    kwargs.setdefault("habilitado", True)
    kwargs.setdefault("timeout_seconds", 1)
    return Recuperador(almacen, embeddings, **kwargs)


def usar_recuperador(recuperador: Recuperador) -> Recuperador:
    app.dependency_overrides[get_recuperador] = lambda: recuperador
    return recuperador


@pytest.fixture(autouse=True)
def recuperacion_falsa():
    """Por defecto, la app recupera de un almacén falso. Una prueba lo cambia con
    `usar_recuperador`; las pruebas limpian los overrides al terminar."""
    return usar_recuperador(recuperador_falso())
