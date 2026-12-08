"""Contrato de GET /health.

Informa el proveedor y el modelo configurados para que el smoke test del CD distinga
el simulado del real sin generar nada (T74). Se leen del proveedor ya construido al
arrancar: ni se lo llama ni se exponen claves. Informa también el estado del RAG
(DA-55, punto 5): la base del corpus, el modelo de embeddings y los fragmentos.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RagHealth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(description="`RAG_ENABLED`. En false, la generación no recupera (solo para medir).")
    database: Literal["ok", "unavailable"] = Field(description="Si la base del corpus (`nutria_rag`) responde.")
    model: Literal["ok", "unavailable"] = Field(description="Si el modelo de embeddings cargó.")
    corpus_version: str | None = Field(description="Versión del corpus ingerido. Null si la base no responde.")
    fragments: int | None = Field(
        description="Fragmentos de esa versión. 0: falta la ingesta. Null si la base no responde."
    )


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(examples=["ok"])
    service: str = Field(examples=["nutria-ia"])
    provider: str = Field(
        description="Proveedor configurado (`AI_PROVIDER`): `fake` es el simulado, sin llamadas externas.",
        examples=["openai"],
    )
    model: str = Field(description="Modelo configurado (`AI_MODEL`).", examples=["gpt-6-luna"])
    timestamp: str = Field(description="Fecha y hora en UTC, ISO 8601.")
    rag: RagHealth = Field(
        description="Estado del RAG. El servicio responde aunque el RAG no esté disponible: la generación sigue "
        "sin bibliografía."
    )
