"""Contrato de la recuperación del RAG (T49; DA-55, punto 2).

`generation.retrieval` de cada respuesta de POST /plan-proposals, y de los errores en
`details.generation`. El backend lo guarda en `ai_generation` (RF-41) y arma el texto
de cada cita con `fragments[].sentences`, sin consultar la base del corpus, a la que no
tiene acceso. No depende de la generación del plan: la reusa la de recetas (T69).
"""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

FragmentCode = Annotated[str, StringConstraints(pattern=r"^F\d+$")]


class RetrievalStatus(StrEnum):
    ok = "ok"
    empty = "empty"
    disabled = "disabled"
    unavailable = "unavailable"


class RetrievalReason(StrEnum):
    database = "database"
    timeout = "timeout"
    model = "model"


class RetrievedFragment(BaseModel):
    """Un fragmento enviado a la IA, con lo que hace falta para mostrar su cita."""

    code: FragmentCode = Field(description="Código con el que el prompt lo presenta (`F1`…`Fn`).")
    fragment_id: str = Field(description="`fragmento.id` en `nutria_rag`.")
    document_id: str
    title: str
    organization: str
    year: int
    page: int = Field(description="Página física del PDF (`pagina_pdf`), la que se cita.")
    section: str | None = Field(
        default=None,
        description="Título de la sección de la guía de la que sale (`fragmento.seccion`). Desde la "
        "`plan_proposal_v12` va en el prompt, para que la IA vea a quién se dirige el fragmento.",
    )
    url: str
    score: float = Field(description="Similitud coseno con la consulta que lo trajo (1 es idéntico).")
    sentences: list[str] = Field(
        min_length=1, description="Las oraciones numeradas, en orden: la oración N es el elemento N-1."
    )


class RetrievalInfo(BaseModel):
    status: RetrievalStatus = Field(
        description="`ok` (hay fragmentos), `empty` (nada que consultar o nada sobre el umbral), "
        "`disabled` (`RAG_ENABLED=false` o una plantilla sin bibliografía) o `unavailable` (falla)."
    )
    reason: RetrievalReason | None = Field(default=None, description="Solo con `unavailable`.")
    corpus_version: str | None = Field(default=None, description="Null si no se llegó a leer la base.")
    embedding_model: str = Field(description="Modelo de embeddings y revisión.")
    query_version: str = Field(description="Versión de las frases de consulta.")
    queries: list[str] = Field(
        default_factory=list,
        description="Los textos de consulta. Salen de nombres del catálogo de patologías, de la categoría "
        "de objetivo y de los tipos de comida: nunca de texto libre del paciente (RNF-07).",
    )
    duration_ms: int
    fragments: list[RetrievedFragment] = Field(default_factory=list, max_length=10)
