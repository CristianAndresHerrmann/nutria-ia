"""Almacén del corpus: búsqueda en la tabla `fragmento` de `nutria_rag` (T49; DA-55,
puntos 4, 6 y 8).

`PGVectorStore` (`langchain-postgres`) sobre la tabla propia, con el rol de solo lectura
(`RAG_DATABASE_URL`) y sin crear tablas: el esquema es el SQL versionado de
`app/rag/sql/`. Búsqueda exacta por distancia coseno (sin índice ANN) y MMR de la
biblioteca. El vector de la consulta lo calcula el recuperador, así una falla del modelo
se distingue de una de la base.

La búsqueda híbrida (texto completo fusionado por RRF) es propia: la de `PGVectorStore`
arma el `tsquery` con un solo idioma y el corpus tiene documentos en español y en
inglés, cada fragmento con su `config_ts`. La calibración decide si se usa.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Protocol

from langchain_core.embeddings import Embeddings
from langchain_postgres import PGEngine, PGVectorStore
from langchain_postgres.v2.indexes import DistanceStrategy
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

TABLA = "fragmento"
COLUMNAS_METADATOS = ["documento_id", "alcance", "pagina_pdf", "oraciones", "version_corpus", "seccion"]
# Constante de la fusión por RRF: la de uso habitual.
RRF_K = 60


@dataclass(frozen=True)
class Busqueda:
    """Cómo se busca cada consulta."""

    k: int
    fetch_k: int
    # 1 es solo similitud; cuanto menor, más diversidad (MMR). La biblioteca toma 0
    # como "sin valor", así que tiene que ser mayor que 0.
    lambda_mult: float
    hibrida: bool = False


@dataclass(frozen=True)
class Candidato:
    fragment_id: str
    documento_id: str
    pagina_pdf: int
    oraciones: tuple[str, ...]
    version_corpus: str
    similitud: float
    seccion: str | None = None


@dataclass(frozen=True)
class Documento:
    id: str
    titulo: str
    organismo: str
    anio: int
    url: str


@dataclass(frozen=True)
class EstadoCorpus:
    version: str | None
    fragmentos: int


class Almacen(Protocol):
    async def buscar(
        self, vector: list[float], texto: str, alcances: tuple[str, ...] | None, busqueda: Busqueda
    ) -> list[Candidato]:
        """Los fragmentos de una consulta, de mayor a menor relevancia. `alcances` None
        busca en todo el corpus."""
        ...

    async def documentos(self, ids: set[str]) -> dict[str, Documento]: ...

    async def estado(self) -> EstadoCorpus: ...

    async def cerrar(self) -> None: ...


def url_asincronica(url: str) -> str:
    """La URL de `RAG_DATABASE_URL` (`postgresql://…`) con el driver asincrónico de
    psycopg, que ya usa la ingesta."""
    for prefijo in ("postgresql://", "postgres://"):
        if url.startswith(prefijo):
            return "postgresql+psycopg://" + url.removeprefix(prefijo)
    return url


class AlmacenPG:
    """`Almacen` sobre `nutria_rag`. Se conecta en el primer uso: si la base no está al
    arrancar, el servicio levante igual y la próxima consulta vuelve a intentar."""

    def __init__(self, url: str, embeddings: Embeddings, pool_size: int = 5) -> None:
        self._engine: AsyncEngine = create_async_engine(
            url_asincronica(url), pool_size=pool_size, pool_pre_ping=True
        )
        self._embeddings = embeddings
        self._store: PGVectorStore | None = None
        self._abriendo = asyncio.Lock()

    async def _abrir(self) -> PGVectorStore:
        if self._store is None:
            async with self._abriendo:
                if self._store is None:
                    self._store = await PGVectorStore.create(
                        PGEngine.from_engine(self._engine),
                        embedding_service=self._embeddings,
                        table_name=TABLA,
                        id_column="id",
                        content_column="texto",
                        embedding_column="embedding",
                        metadata_columns=COLUMNAS_METADATOS,
                        metadata_json_column=None,
                        distance_strategy=DistanceStrategy.COSINE_DISTANCE,
                    )
        return self._store

    async def buscar(
        self, vector: list[float], texto: str, alcances: tuple[str, ...] | None, busqueda: Busqueda
    ) -> list[Candidato]:
        if busqueda.hibrida:
            return await self._hibrida(vector, texto, alcances, busqueda)
        store = await self._abrir()
        filtro = {"alcance": {"$in": list(alcances)}} if alcances is not None else None
        resultados = await store.amax_marginal_relevance_search_with_score_by_vector(
            vector, k=busqueda.k, fetch_k=busqueda.fetch_k, lambda_mult=busqueda.lambda_mult, filter=filtro
        )
        candidatos = [
            Candidato(
                fragment_id=str(documento.id),
                documento_id=documento.metadata["documento_id"],
                pagina_pdf=documento.metadata["pagina_pdf"],
                oraciones=tuple(documento.metadata["oraciones"]),
                version_corpus=documento.metadata["version_corpus"],
                similitud=1.0 - float(distancia),
                seccion=documento.metadata.get("seccion"),
            )
            for documento, distancia in resultados
        ]
        return sorted(candidatos, key=lambda c: c.similitud, reverse=True)

    async def _hibrida(
        self, vector: list[float], texto: str, alcances: tuple[str, ...] | None, busqueda: Busqueda
    ) -> list[Candidato]:
        """Densa y de texto completo, cada una con `fetch_k` resultados, fusionadas por
        RRF. El texto completo usa la configuración de idioma de cada fragmento, con las
        palabras de la consulta unidas por OR."""
        filtro = "AND alcance = ANY(:alcances)" if alcances is not None else ""
        columnas = (
            "id::text AS id, documento_id, pagina_pdf, oraciones, version_corpus, seccion, "
            "1 - (embedding <=> CAST(:vector AS vector)) AS similitud"
        )
        consulta_ts = "to_tsquery(config_ts, replace(plainto_tsquery(config_ts, :texto)::text, ' & ', ' | '))"
        densa = f"""
            SELECT {columnas} FROM fragmento WHERE true {filtro}
            ORDER BY embedding <=> CAST(:vector AS vector) LIMIT :n
        """
        textual = f"""
            SELECT {columnas} FROM fragmento WHERE tsv @@ {consulta_ts} {filtro}
            ORDER BY ts_rank_cd(tsv, {consulta_ts}) DESC LIMIT :n
        """
        parametros = {"vector": str(list(vector)), "texto": texto, "n": busqueda.fetch_k}
        if alcances is not None:
            parametros["alcances"] = list(alcances)
        async with self._engine.connect() as conexion:
            filas_densa = (await conexion.execute(text(densa), parametros)).mappings().all()
            filas_textual = (await conexion.execute(text(textual), parametros)).mappings().all()

        puntaje: dict[str, float] = {}
        filas: dict[str, dict] = {}
        for lista in (filas_densa, filas_textual):
            for rango, fila in enumerate(lista):
                puntaje[fila["id"]] = puntaje.get(fila["id"], 0.0) + 1.0 / (RRF_K + rango + 1)
                filas[fila["id"]] = dict(fila)
        elegidos = sorted(puntaje, key=puntaje.get, reverse=True)[: busqueda.k]
        return [
            Candidato(
                fragment_id=id_,
                documento_id=filas[id_]["documento_id"],
                pagina_pdf=filas[id_]["pagina_pdf"],
                oraciones=tuple(filas[id_]["oraciones"]),
                version_corpus=filas[id_]["version_corpus"],
                similitud=float(filas[id_]["similitud"]),
                seccion=filas[id_]["seccion"],
            )
            for id_ in elegidos
        ]

    async def documentos(self, ids: set[str]) -> dict[str, Documento]:
        if not ids:
            return {}
        async with self._engine.connect() as conexion:
            filas = (
                await conexion.execute(
                    text("SELECT id, titulo, organismo, anio, url FROM documento WHERE id = ANY(:ids)"),
                    {"ids": sorted(ids)},
                )
            ).mappings().all()
        return {fila["id"]: Documento(**fila) for fila in filas}

    async def estado(self) -> EstadoCorpus:
        async with self._engine.connect() as conexion:
            fila = (
                await conexion.execute(text("SELECT max(version_corpus) AS version, count(*) AS n FROM fragmento"))
            ).mappings().one()
        return EstadoCorpus(version=fila["version"], fragmentos=fila["n"])

    async def cerrar(self) -> None:
        await self._engine.dispose()
