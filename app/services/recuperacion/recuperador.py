"""Recuperador del RAG: corre las consultas, une los resultados y arma `retrieval`
(T49; DA-55, puntos 2, 4 y 5).

- Hasta `k_por_consulta` fragmentos por consulta, con MMR, sobre el umbral de similitud.
  Con `k_general`, de esos k salen a lo sumo `k_general` de los documentos generales y el
  resto de las guías del alcance: los generales (GAPA, su Manual) son muchos y, sin
  reparto, desplazan a la guía de la patología o del objetivo.
- Une los resultados de todas las consultas sin repetidos, alternando por puesto (el
  primero de cada consulta, después el segundo…), para que ningún aspecto quede afuera,
  y corta en `total`. Las consultas de base (alimentación saludable, `consulta_v2`) se
  unen después, con `cupo_base` lugares reservados: no desplazan a las del paciente, y
  ocupan los lugares que esas no llenen. Los códigos `F1…Fn` siguen ese orden.
- Falla registrada, sin cortar la generación (punto 5): una falla del modelo, de la base
  (después de un reintento) o pasar `RAG_TIMEOUT_SECONDS` dan `status: unavailable` con su
  `reason`, y la generación sigue sin fragmentos.

No depende de la generación del plan: recibe `DatosDeConsulta` y devuelve
`RetrievalInfo`, así lo reusa la generación de recetas (T69).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal

from langchain_core.embeddings import Embeddings

from app.rag.embeddings import MODELO_EMBEDDINGS
from app.schemas.recuperacion import (
    RetrievalInfo,
    RetrievalReason,
    RetrievalStatus,
    RetrievedFragment,
)
from app.services.recuperacion.almacen import Almacen, Busqueda, Candidato
from app.services.recuperacion.consultas import (
    GENERAL,
    QUERY_VERSION,
    Consulta,
    DatosDeConsulta,
    armar,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Parametros:
    """Los valores salen de la calibración por recall contra la matriz de T57
    (`app/rag/calibracion.py`, docs/mediciones-de-recuperacion/, 08/12/2026, corpus sin los
    testimonios de OBE): 13 de 13 pautas DM2 y OBE, y 5 de las 11 pautas GEN en cada grupo.
    Sin reparto da 11 de 13.
    Sin generales y sin MMR llegaba a 13, pero sin ninguna pauta GEN y sin diversidad, y
    DA-55 pide buscar en las guías propias y en las generales, con MMR. La búsqueda
    híbrida no pasó de 10 de 13 en ninguna combinación."""

    k_por_consulta: int = 4
    # Cuántos de los k de una consulta pueden salir de los documentos generales. None: sin
    # reparto, una sola búsqueda en el alcance y los generales juntos. No se aplica a una
    # consulta sin alcance propio (patología desconocida o que va solo a los generales).
    # Desde `consulta_v2` es 0: las guías generales llegan por las consultas de base, y
    # cada consulta del paciente busca solo en su guía (DA-63).
    k_general: int | None = 0
    total: int = 10
    # Lugares de `total` reservados para las consultas de base, si traen algo. Los que no
    # usan las del paciente también son de las de base. None: sin reserva, todas las
    # consultas se alternan juntas. Con 5, DM2 y OBE siguen en 13 de 13 y las pautas GEN
    # que llegan con una patología pasan de 5 a 10 de 11 (DA-63).
    cupo_base: int | None = 5
    # Similitud coseno mínima (1 - distancia) de un fragmento para entrar. e5 da
    # similitudes altas y juntas: los fragmentos de las consultas rondan 0,87 a 0,91.
    # Con 0,87 llegan masa muscular y bajo peso en mayores, que con 0,88 quedaban afuera, sin
    # cambiar el recall ni las pautas GEN (DA-71).
    umbral: float = 0.87
    fetch_k: int = 20
    lambda_mult: float = 0.7
    hibrida: bool = False

    def busqueda(self, k: int) -> Busqueda:
        return Busqueda(k=k, fetch_k=self.fetch_k, lambda_mult=self.lambda_mult, hibrida=self.hibrida)


class _FallaModelo(Exception):
    pass


class _FallaBase(Exception):
    pass


@dataclass(frozen=True)
class EstadoRag:
    enabled: bool
    database: Literal["ok", "unavailable"]
    model: Literal["ok", "unavailable"]
    corpus_version: str | None
    fragments: int | None


class Recuperador:
    def __init__(
        self,
        almacen: Almacen | None,
        embeddings: Embeddings,
        *,
        habilitado: bool,
        timeout_seconds: float,
        parametros: Parametros | None = None,
        modelo: str = MODELO_EMBEDDINGS,
    ) -> None:
        # `almacen` None: no hay `RAG_DATABASE_URL`, y la recuperación da `unavailable`.
        self.almacen = almacen
        self.embeddings = embeddings
        self.habilitado = habilitado
        self.timeout_seconds = timeout_seconds
        self.parametros = parametros or Parametros()
        self.modelo = modelo

    def _info(self, status: RetrievalStatus, inicio: float, **campos) -> RetrievalInfo:
        return RetrievalInfo(
            status=status,
            embedding_model=self.modelo,
            query_version=QUERY_VERSION,
            duration_ms=round((time.perf_counter() - inicio) * 1000),
            **campos,
        )

    def deshabilitada(self) -> RetrievalInfo:
        """`disabled`: con `RAG_ENABLED=false` o con una plantilla sin bibliografía."""
        return self._info(RetrievalStatus.disabled, time.perf_counter())

    async def recuperar(self, datos: DatosDeConsulta) -> RetrievalInfo:
        inicio = time.perf_counter()
        if not self.habilitado:
            return self.deshabilitada()
        consultas = armar(datos)
        textos = [c.texto for c in consultas]
        if not consultas:
            return self._info(RetrievalStatus.empty, inicio)
        try:
            fragmentos, version = await asyncio.wait_for(self._buscar(consultas), timeout=self.timeout_seconds)
        except TimeoutError:
            return self._falla(RetrievalReason.timeout, inicio, textos)
        except _FallaModelo as error:
            logger.error("rag modelo no disponible: %s", error.__cause__ or error)
            return self._falla(RetrievalReason.model, inicio, textos)
        except _FallaBase as error:
            logger.error("rag base no disponible: %s", type(error.__cause__).__name__ if error.__cause__ else error)
            return self._falla(RetrievalReason.database, inicio, textos)
        status = RetrievalStatus.ok if fragmentos else RetrievalStatus.empty
        return self._info(status, inicio, corpus_version=version, queries=textos, fragments=fragmentos)

    def _falla(self, reason: RetrievalReason, inicio: float, textos: list[str]) -> RetrievalInfo:
        return self._info(RetrievalStatus.unavailable, inicio, reason=reason, queries=textos)

    def _vectorizar(self, textos: list[str]) -> list[list[float]]:
        return [self.embeddings.embed_query(t) for t in textos]

    async def _buscar(self, consultas) -> tuple[list[RetrievedFragment], str | None]:
        if self.almacen is None:
            raise _FallaBase("Falta RAG_DATABASE_URL")
        try:
            vectores = await asyncio.to_thread(self._vectorizar, [c.texto for c in consultas])
        except Exception as error:
            raise _FallaModelo(str(error)) from error

        for intento in (1, 2):
            try:
                por_consulta = await asyncio.gather(
                    *(self._consultar(v, c) for v, c in zip(vectores, consultas, strict=True))
                )
                elegidos = self._unir(por_consulta, [c.de_base for c in consultas])
                documentos = await self.almacen.documentos({c.documento_id for c in elegidos})
                version = elegidos[0].version_corpus if elegidos else (await self.almacen.estado()).version
                break
            except Exception as error:
                if intento == 2:
                    raise _FallaBase(str(error)) from error
                logger.warning("rag reintenta la base después de %s", type(error).__name__)

        fragmentos = []
        for candidato in elegidos:
            documento = documentos.get(candidato.documento_id)
            if documento is None:
                continue
            fragmentos.append(
                RetrievedFragment(
                    code=f"F{len(fragmentos) + 1}",
                    fragment_id=candidato.fragment_id,
                    document_id=documento.id,
                    title=documento.titulo,
                    organization=documento.organismo,
                    year=documento.anio,
                    page=candidato.pagina_pdf,
                    section=candidato.seccion,
                    url=documento.url,
                    score=round(candidato.similitud, 4),
                    sentences=list(candidato.oraciones),
                )
            )
        return fragmentos, version

    async def _consultar(self, vector: list[float], consulta: Consulta) -> list[Candidato]:
        p = self.parametros
        propios = tuple(a for a in consulta.alcances or () if a != GENERAL)
        if p.k_general is None or not propios:
            return await self.almacen.buscar(vector, consulta.texto, consulta.alcances, p.busqueda(p.k_por_consulta))
        k_general = min(p.k_general, p.k_por_consulta)
        busquedas = [self.almacen.buscar(vector, consulta.texto, propios, p.busqueda(p.k_por_consulta - k_general))]
        if k_general:
            busquedas.append(self.almacen.buscar(vector, consulta.texto, (GENERAL,), p.busqueda(k_general)))
        resultados = await asyncio.gather(*busquedas)
        return sorted((c for lista in resultados for c in lista), key=lambda c: c.similitud, reverse=True)

    def _unir(self, por_consulta: list[list[Candidato]], de_base: list[bool] | None = None) -> list[Candidato]:
        """Sobre el umbral, alternando por puesto entre las consultas, sin repetidos y
        hasta `total`. Con `cupo_base`, primero las del paciente hasta `total - cupo_base`
        y después las de base hasta `total`."""
        p = self.parametros
        de_base = de_base or [False] * len(por_consulta)
        listas = [[c for c in lista if c.similitud >= p.umbral][: p.k_por_consulta] for lista in por_consulta]
        elegidos: list[Candidato] = []
        vistos: set[str] = set()

        def alternar(grupo: list[list[Candidato]], hasta: int) -> None:
            for puesto in range(p.k_por_consulta):
                for lista in grupo:
                    if len(elegidos) >= hasta:
                        return
                    if puesto < len(lista) and lista[puesto].fragment_id not in vistos:
                        vistos.add(lista[puesto].fragment_id)
                        elegidos.append(lista[puesto])

        if p.cupo_base is None:
            alternar(listas, p.total)
            return elegidos
        propias = [lista for lista, base in zip(listas, de_base, strict=True) if not base]
        base = [lista for lista, es_base in zip(listas, de_base, strict=True) if es_base]
        hay_base = any(base)
        alternar(propias, p.total - min(p.cupo_base, p.total) if hay_base else p.total)
        alternar(base, p.total)
        return elegidos

    async def precargar(self) -> None:
        """Al arrancar: carga el modelo y comprueba la base. Una falla queda en el log
        como error, sin impedir que el servicio levante (punto 5)."""
        if not self.habilitado:
            logger.info("rag deshabilitado (RAG_ENABLED=false)")
            return
        estado = await self.estado()
        if estado.model != "ok" or estado.database != "ok":
            logger.error("rag no disponible al arrancar: modelo=%s base=%s", estado.model, estado.database)
        elif not estado.fragments:
            logger.error("rag sin fragmentos en nutria_rag: falta correr la ingesta")
        else:
            logger.info("rag listo: %s, %d fragmentos", estado.corpus_version, estado.fragments)

    async def estado(self) -> EstadoRag:
        """Para /health y el arranque: el modelo, la base y el corpus vigente."""
        try:
            await asyncio.to_thread(self.embeddings.embed_query, "estado")
            modelo = "ok"
        except Exception as error:  # noqa: BLE001 — /health informa cualquier falla, nunca la propaga
            logger.warning("rag modelo: %s", error)
            modelo = "unavailable"
        version, fragmentos, base = None, None, "unavailable"
        if self.almacen is not None:
            try:
                corpus = await asyncio.wait_for(self.almacen.estado(), timeout=self.timeout_seconds)
                version, fragmentos, base = corpus.version, corpus.fragmentos, "ok"
            except Exception as error:  # noqa: BLE001 — ídem
                logger.warning("rag base: %s", type(error).__name__)
        return EstadoRag(self.habilitado, base, modelo, version, fragmentos)

    async def cerrar(self) -> None:
        if self.almacen is not None:
            await self.almacen.cerrar()
