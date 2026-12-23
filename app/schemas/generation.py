"""Lo común a toda generación con IA (plan y receta): los datos de la llamada al
proveedor, los códigos de error y cada incumplimiento del contrato."""

from enum import StrEnum

from pydantic import BaseModel, Field


class ProviderCallInfo(BaseModel):
    """Datos de la llamada al proveedor que el backend registra en ai_generation
    (RF-41, RNF-11)."""

    provider: str
    model: str
    template_version: str
    duration_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = Field(default=None, description="Incluye los tokens de razonamiento.")
    reasoning_tokens: int | None = Field(
        default=None,
        description="Parte de output_tokens que el modelo usó para razonar. Null si el proveedor no la informa.",
    )
    raw_response: str | None = Field(
        default=None, description="Respuesta cruda del proveedor. Null solo si no respondió (timeout o falla)."
    )


class ContractViolation(BaseModel):
    loc: list[str | int]
    msg: str


class GenerationErrorCode(StrEnum):
    provider_timeout = "PROVIDER_TIMEOUT"
    provider_error = "PROVIDER_ERROR"
    invalid_provider_output = "INVALID_PROVIDER_OUTPUT"
