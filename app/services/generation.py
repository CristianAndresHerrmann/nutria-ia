"""Lo común a la generación del plan y a la de recetas: la llamada al proveedor con su
tope de tiempo, los datos que se registran y el estado HTTP de cada error."""

import asyncio
import time
from collections.abc import Awaitable

from pydantic import ValidationError

from app.providers.base import PlanProvider, ProviderOutput, ProviderTimeoutError
from app.schemas.generation import ContractViolation, GenerationErrorCode

ERRORS = {
    GenerationErrorCode.provider_timeout: (504, "El proveedor de IA no respondió a tiempo"),
    GenerationErrorCode.provider_error: (502, "El proveedor de IA falló al generar la propuesta"),
    GenerationErrorCode.invalid_provider_output: (
        502,
        "La respuesta del proveedor de IA no respeta el contrato de la propuesta",
    ),
}


async def with_timeout(call: Awaitable[ProviderOutput], timeout_seconds: float) -> ProviderOutput:
    """El tope del servicio sale con el mismo error que el del proveedor."""
    try:
        return await asyncio.wait_for(call, timeout=timeout_seconds)
    except TimeoutError as exc:
        raise ProviderTimeoutError("El proveedor superó el tope del servicio") from exc


def call_data(
    provider: PlanProvider, template_version: str, started: float, output: ProviderOutput | None = None
) -> dict:
    """Los campos de ProviderCallInfo. `started` es un time.perf_counter()."""
    return {
        "provider": provider.name,
        "model": provider.model,
        "template_version": template_version,
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "input_tokens": output.input_tokens if output else None,
        "output_tokens": output.output_tokens if output else None,
        "reasoning_tokens": output.reasoning_tokens if output else None,
        "raw_response": output.text if output else None,
    }


def contract_violations(exc: ValidationError) -> list[ContractViolation]:
    return [
        ContractViolation(loc=list(error["loc"]), msg=error["msg"])
        for error in exc.errors(include_url=False, include_context=False, include_input=False)
    ]
