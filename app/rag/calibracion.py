"""Calibración de la recuperación por recall contra la matriz de T57 (T49; DA-55, punto 4).

Uso, desde la raíz `nutria/`: `npm run rag:calibrar` (con el corpus ingerido). Escribe un
JSON con fecha en `docs/mediciones-de-recuperacion/` y muestra una tabla. La
recuperación se evalúa aparte de la generación, sin llamar a ningún proveedor.

- **Recall.** Cada pauta DM2 y OBE de `docs/pautas-de-adecuacion.md` cita páginas de su
  guía. Una pauta queda cubierta si las consultas de su patología (DM2: `Diabetes`) o de
  su objetivo (OBE: `lose_weight`), con las cuatro comidas, traen algún fragmento de una
  de esas páginas. Además se cuentan los fragmentos útiles: los de páginas citadas.
- **Pautas generales (GEN), aparte.** Valen para cualquier paciente y citan la GAPA y su
  Manual (documentos `general`): se cuenta cuántas trae cada grupo. No entran en el
  recall de DA-55, pero muestran qué se pierde si los generales quedan afuera.
- **Barrido.** k por consulta, reparto con los generales, umbral, peso de MMR y búsqueda
  híbrida, con el `Recuperador` y el almacén reales sobre `nutria_rag`, ordenado por
  recall, después por fragmentos útiles y después por umbral (uno más alto deja afuera
  más fragmentos poco parecidos). La configuración vigente (`Parametros`) se decide con
  esa tabla y queda en el código: el comando la mide, no la cambia.
- **Fragmentados alternativos** (`--fragmentos <jsonl>`): el `HybridChunker` de Docling o
  el contexto generado por fragmento se comparan contra el corpus ingerido con el mismo
  arnés en memoria (búsqueda exacta y el MMR de LangChain), con la configuración vigente.
  Cada línea del JSONL es un fragmento: `id`, `documento_id`, `alcance`, `pagina_pdf`,
  `oraciones` y `texto_vectorizado`; se vectoriza acá con e5-small.

Los cambios de la recuperación (consultas, parámetros, fragmentado, modelo) se miden con
este comando antes de adoptarse, como la cuantización int8 (DA-55, punto 7).
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import datetime as dt
import itertools
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from langchain_core.vectorstores.utils import maximal_marginal_relevance
from sqlalchemy import text

from app.config import get_settings
from app.rag.embeddings import MODELO_EMBEDDINGS, E5Embeddings
from app.schemas.plan_proposal import GoalCategory
from app.services.recuperacion.almacen import (
    AlmacenPG,
    Busqueda,
    Candidato,
    Documento,
    EstadoCorpus,
)
from app.services.recuperacion.consultas import QUERY_VERSION, DatosDeConsulta
from app.services.recuperacion.recuperador import Parametros, Recuperador


@dataclass(frozen=True)
class Pauta:
    id: str
    documento_id: str
    paginas: tuple[int, ...]


# docs/pautas-de-adecuacion.md (DA-41): la página es la del PDF (`pagina_pdf`), que en DM2
# y OBE coincide con la impresa. DM2 es el documento 08 y OBE el 12.
PAUTAS = (
    Pauta("PA-DM2-01", "08", (248, 249, 251)),
    Pauta("PA-DM2-02", "08", (251,)),
    Pauta("PA-DM2-03", "08", (251,)),
    Pauta("PA-DM2-04", "08", (250,)),
    Pauta("PA-DM2-05", "08", (252,)),
    Pauta("PA-DM2-06", "08", (253,)),
    Pauta("PA-OBE-01", "12", (25,)),
    Pauta("PA-OBE-02", "12", (25, 30)),
    Pauta("PA-OBE-03", "12", (32,)),
    Pauta("PA-OBE-04", "12", (33,)),
    Pauta("PA-OBE-05", "12", (33,)),
    Pauta("PA-OBE-06", "12", (33,)),
    Pauta("PA-OBE-07", "12", (31,)),
)

# GAPA es el documento 01 y su Manual el 02. En el Manual la página impresa no coincide
# con la del PDF: van las del PDF, que la matriz indica entre paréntesis.
PAUTAS_GEN = (
    Pauta("PA-GEN-01", "01", (26,)),
    Pauta("PA-GEN-02", "01", (26,)),
    Pauta("PA-GEN-03", "01", (26,)),
    Pauta("PA-GEN-04", "01", (26,)),
    Pauta("PA-GEN-05", "01", (27,)),
    Pauta("PA-GEN-06", "01", (27,)),
    Pauta("PA-GEN-07", "01", (27,)),
    Pauta("PA-GEN-08", "01", (27,)),
    Pauta("PA-GEN-09", "02", (21,)),
    Pauta("PA-GEN-10", "02", (22,)),
    Pauta("PA-GEN-11", "02", (19, 20)),
)

# Qué consulta cada grupo de pautas: los datos estructurados que traería un paciente.
GRUPOS = {
    "DM2": DatosDeConsulta(patologias=("Diabetes",)),
    "OBE": DatosDeConsulta(goal_category=GoalCategory.LOSE_WEIGHT),
}

GRILLA = {
    "k_por_consulta": (2, 3, 4),
    "k_general": (None, 0, 1, 2),
    "umbral": (0.0, 0.86, 0.87, 0.88, 0.89, 0.90),
    "lambda_mult": (0.3, 0.5, 0.7, 1.0),
    "hibrida": (False, True),
}


@dataclass(frozen=True)
class ResultadoGrupo:
    cubiertas: list[str]
    total: int
    utiles: int
    fragmentos: int
    gen_cubiertas: list[str]


def _cubiertas(pautas, traidos: set[tuple[str, int]]) -> list[str]:
    return [p.id for p in pautas if any((p.documento_id, pagina) in traidos for pagina in p.paginas)]


def evaluar(grupo: str, fragmentos: list[tuple[str, int]]) -> ResultadoGrupo:
    """`fragmentos`: (documento, página) de cada fragmento recuperado para el grupo."""
    pautas = [p for p in PAUTAS if p.id.startswith(f"PA-{grupo}-")]
    traidos = set(fragmentos)
    citadas = {(p.documento_id, pagina) for p in pautas for pagina in p.paginas}
    utiles = sum(1 for f in fragmentos if f in citadas)
    return ResultadoGrupo(
        _cubiertas(pautas, traidos), len(pautas), utiles, len(fragmentos), _cubiertas(PAUTAS_GEN, traidos)
    )


async def medir(recuperador: Recuperador) -> dict[str, ResultadoGrupo]:
    resultados = {}
    for grupo, datos in GRUPOS.items():
        info = await recuperador.recuperar(datos)
        if info.status not in ("ok", "empty"):
            raise RuntimeError(f"La recuperación no está disponible ({info.status}, {info.reason})")
        resultados[grupo] = evaluar(grupo, [(f.document_id, f.page) for f in info.fragments])
    return resultados


def _fila(parametros: Parametros, resultados: dict[str, ResultadoGrupo]) -> dict:
    return {
        "parametros": dataclasses.asdict(parametros),
        "recall": sum(len(r.cubiertas) for r in resultados.values()),
        "utiles": sum(r.utiles for r in resultados.values()),
        "gen": sum(len(r.gen_cubiertas) for r in resultados.values()),
        "grupos": {g: dataclasses.asdict(r) for g, r in resultados.items()},
    }


def _orden(fila: dict) -> tuple:
    return (fila["recall"], fila["utiles"], fila["parametros"]["umbral"])


async def barrer(recuperador: Recuperador, base: Parametros) -> list[dict]:
    filas = []
    for k, k_general, umbral, lambda_mult, hibrida in itertools.product(*GRILLA.values()):
        # La híbrida fusiona por RRF, sin MMR: el peso no cambia nada.
        if hibrida and lambda_mult != GRILLA["lambda_mult"][0]:
            continue
        if k_general is not None and k_general >= k:
            continue
        parametros = dataclasses.replace(
            base, k_por_consulta=k, k_general=k_general, umbral=umbral, lambda_mult=lambda_mult, hibrida=hibrida
        )
        recuperador.parametros = parametros
        filas.append(_fila(parametros, await medir(recuperador)))
    return sorted(filas, key=_orden, reverse=True)


@dataclass(frozen=True)
class FragmentoEnMemoria:
    id: str
    documento_id: str
    alcance: str
    pagina_pdf: int
    oraciones: tuple[str, ...]
    vector: np.ndarray


class AlmacenEnMemoria:
    """Búsqueda exacta por coseno y el MMR de LangChain, sobre fragmentos cargados en
    memoria: para comparar fragmentados sin reemplazar el corpus ingerido."""

    def __init__(self, fragmentos: list[FragmentoEnMemoria], documentos: dict[str, Documento], version: str):
        self._fragmentos = fragmentos
        self._matriz = np.stack([f.vector for f in fragmentos])
        self._documentos = documentos
        self._version = version

    async def buscar(self, vector, texto, alcances, busqueda: Busqueda) -> list[Candidato]:
        consulta = np.asarray(vector, dtype=np.float32)
        indices = [
            i for i, f in enumerate(self._fragmentos) if alcances is None or f.alcance in alcances
        ]
        similitudes = self._matriz[indices] @ consulta
        orden = np.argsort(-similitudes)[: busqueda.fetch_k]
        candidatos_idx = [indices[i] for i in orden]
        elegidos = maximal_marginal_relevance(
            consulta, [self._matriz[i] for i in candidatos_idx], k=busqueda.k, lambda_mult=busqueda.lambda_mult
        )
        resultado = []
        for posicion in sorted(elegidos):
            f = self._fragmentos[candidatos_idx[posicion]]
            resultado.append(
                Candidato(f.id, f.documento_id, f.pagina_pdf, f.oraciones, self._version, float(similitudes[orden[posicion]]))
            )
        return sorted(resultado, key=lambda c: c.similitud, reverse=True)

    async def documentos(self, ids: set[str]) -> dict[str, Documento]:
        return {i: self._documentos[i] for i in ids if i in self._documentos}

    async def estado(self) -> EstadoCorpus:
        return EstadoCorpus(self._version, len(self._fragmentos))

    async def cerrar(self) -> None:
        pass


async def _cargar_ingerido(almacen: AlmacenPG) -> tuple[list[FragmentoEnMemoria], dict[str, Documento], str]:
    """El corpus ingerido, con sus vectores, para el arnés en memoria."""
    async with almacen._engine.connect() as conexion:
        filas = (
            await conexion.execute(
                text(
                    "SELECT id::text AS id, documento_id, alcance, pagina_pdf, oraciones, "
                    "embedding::text AS embedding, version_corpus FROM fragmento"
                )
            )
        ).mappings().all()
    fragmentos = [
        FragmentoEnMemoria(
            f["id"], f["documento_id"], f["alcance"], f["pagina_pdf"], tuple(f["oraciones"]),
            np.asarray(json.loads(f["embedding"]), dtype=np.float32),
        )
        for f in filas
    ]
    documentos = await almacen.documentos({f.documento_id for f in fragmentos})
    return fragmentos, documentos, filas[0]["version_corpus"]


def _cargar_alternativo(ruta: Path, embeddings: E5Embeddings) -> list[FragmentoEnMemoria]:
    filas = [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines() if linea.strip()]
    vectores = embeddings.embed_documents([f["texto_vectorizado"] for f in filas])
    return [
        FragmentoEnMemoria(
            str(f["id"]), f["documento_id"], f["alcance"], f["pagina_pdf"], tuple(f["oraciones"]),
            np.asarray(v, dtype=np.float32),
        )
        for f, v in zip(filas, vectores, strict=True)
    ]


def _tabla(filas: list[dict], n: int = 15) -> str:
    lineas = [
        "| k | generales | umbral | lambda | híbrida | DM2 | OBE | recall | útiles | GEN en DM2 · OBE |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for fila in filas[:n]:
        p, g = fila["parametros"], fila["grupos"]
        lineas.append(
            f"| {p['k_por_consulta']} | {'—' if p['k_general'] is None else p['k_general']} | {p['umbral']} | {p['lambda_mult']} | {'sí' if p['hibrida'] else 'no'} "
            f"| {len(g['DM2']['cubiertas'])}/{g['DM2']['total']} ({g['DM2']['utiles']}) "
            f"| {len(g['OBE']['cubiertas'])}/{g['OBE']['total']} ({g['OBE']['utiles']}) "
            f"| {fila['recall']}/{len(PAUTAS)} | {fila['utiles']} "
            f"| {len(g['DM2']['gen_cubiertas'])} · {len(g['OBE']['gen_cubiertas'])} de {len(PAUTAS_GEN)} |"
        )
    return "\n".join(lineas)


async def calibrar(args: argparse.Namespace) -> dict:
    settings = get_settings()
    if not settings.rag_database_url:
        raise SystemExit("Falta RAG_DATABASE_URL (la arma el compose desde nutria-backend/.env).")
    embeddings = E5Embeddings()
    almacen = AlmacenPG(settings.rag_database_url, embeddings)
    # Sin tope de tiempo: se mide recall, no latencia.
    recuperador = Recuperador(almacen, embeddings, habilitado=True, timeout_seconds=120)
    try:
        estado = await almacen.estado()
        if not estado.fragmentos:
            raise SystemExit("nutria_rag no tiene fragmentos: correr antes `npm run rag:ingesta`.")
        vigente = Parametros()
        recuperador.parametros = vigente
        resultado = {
            "fecha": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "etiqueta": args.label,
            "corpus_version": estado.version,
            "fragmentos": estado.fragmentos,
            "embedding_model": MODELO_EMBEDDINGS,
            "query_version": QUERY_VERSION,
            "pautas": [dataclasses.asdict(p) for p in PAUTAS],
            "pautas_gen": [dataclasses.asdict(p) for p in PAUTAS_GEN],
            "vigente": _fila(vigente, await medir(recuperador)),
        }
        filas = await barrer(recuperador, vigente)
        resultado["mejor_recall"] = filas[0]
        resultado["barrido"] = filas

        if args.fragmentos:
            if vigente.hibrida:
                raise SystemExit("La comparación en memoria es solo densa, y la vigente es híbrida.")
            ingerido, documentos, version = await _cargar_ingerido(almacen)
            comparacion = {}
            for nombre, fragmentos in (
                ("ingerido", ingerido),
                (args.fragmentos.name, _cargar_alternativo(args.fragmentos, embeddings)),
            ):
                en_memoria = Recuperador(
                    AlmacenEnMemoria(fragmentos, documentos, version), embeddings, habilitado=True,
                    timeout_seconds=120, parametros=vigente,
                )
                comparacion[nombre] = _fila(vigente, await medir(en_memoria)) | {"fragmentos": len(fragmentos)}
            resultado["comparacion_en_memoria"] = comparacion
        return resultado
    finally:
        await recuperador.cerrar()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calibración de la recuperación del RAG por recall (T57).")
    parser.add_argument("--out", type=Path, required=True, help="carpeta de las mediciones")
    parser.add_argument("--label", default="calibracion", help="etiqueta del archivo")
    parser.add_argument("--fragmentos", type=Path, help="JSONL de un fragmentado alternativo, comparado en memoria")
    parser.add_argument("--filas", type=int, default=15, help="filas de la tabla")
    args = parser.parse_args(argv)

    resultado = asyncio.run(calibrar(args))
    args.out.mkdir(parents=True, exist_ok=True)
    salida = args.out / f"{dt.date.today().isoformat()}-{args.label}.json"
    salida.write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    vigente = resultado["vigente"]
    print(f"{resultado['corpus_version']}, {resultado['fragmentos']} fragmentos, {MODELO_EMBEDDINGS}, {QUERY_VERSION}")
    print(
        f"Parámetros vigentes {vigente['parametros']}: recall {vigente['recall']}/{len(PAUTAS)}, "
        f"útiles {vigente['utiles']}, GEN {vigente['gen']}"
    )
    print(_tabla(resultado["barrido"], args.filas))
    for nombre, fila in resultado.get("comparacion_en_memoria", {}).items():
        print(
            f"En memoria, {nombre} ({fila['fragmentos']} fragmentos): recall {fila['recall']}/{len(PAUTAS)}, "
            f"útiles {fila['utiles']}, GEN {fila['gen']}"
        )
    print(f"Escrito {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
