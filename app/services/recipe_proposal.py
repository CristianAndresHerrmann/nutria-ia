"""Generación de la propuesta de receta (T69; RF-39, DA-70).

Arma el prompt, llama al proveedor y valida la respuesta contra el contrato. No usa el
RAG ni aplica reglas clínicas: los ingredientes los valida el motor del backend (DA-01).
"""

import logging
import time

from pydantic import ValidationError

from app.errors import GenerationError
from app.prompts import RECIPE_PROPOSAL_TEMPLATE_VERSION, render_recipe_prompt
from app.providers.base import (
    PlanProvider,
    ProviderFailureError,
    ProviderTimeoutError,
)
from app.providers.schema import RECIPE_PROPOSAL
from app.schemas.generation import (
    ContractViolation,
    GenerationErrorCode,
    ProviderCallInfo,
)
from app.schemas.recipe_proposal import (
    RecipeGenerationErrorBody,
    RecipeGenerationErrorDetails,
    RecipeGenerationErrorResponse,
    RecipeProposal,
    RecipeProposalRequest,
    RecipeProposalResponse,
)
from app.services.generation import (
    ERRORS,
    call_data,
    contract_violations,
    with_timeout,
)

logger = logging.getLogger(__name__)


async def generate_recipe_proposal(
    request: RecipeProposalRequest,
    provider: PlanProvider,
    timeout_seconds: float,
    template_version: str = RECIPE_PROPOSAL_TEMPLATE_VERSION,
) -> RecipeProposalResponse:
    prompt = render_recipe_prompt(request, template_version)
    started = time.perf_counter()

    def info(output=None) -> ProviderCallInfo:
        return ProviderCallInfo(**call_data(provider, template_version, started, output))

    try:
        output = await with_timeout(provider.generate(prompt, request, output_format=RECIPE_PROPOSAL), timeout_seconds)
    except ProviderTimeoutError:
        raise _error(GenerationErrorCode.provider_timeout, info()) from None
    except ProviderFailureError:
        raise _error(GenerationErrorCode.provider_error, info()) from None

    generation = info(output)
    try:
        proposal = RecipeProposal.model_validate_json(output.text, strict=True)
    except ValidationError as exc:
        raise _error(
            GenerationErrorCode.invalid_provider_output, generation, contract_violations(exc)
        ) from None

    violations = proposal.violations_against(request)
    if violations:
        raise _error(GenerationErrorCode.invalid_provider_output, generation, violations)

    _trace("success", generation)
    return RecipeProposalResponse(proposal=proposal, generation=generation)


def _error(
    code: GenerationErrorCode, generation: ProviderCallInfo, violations: list[ContractViolation] | None = None
) -> GenerationError:
    _trace(code.value, generation)
    status_code, message = ERRORS[code]
    body = RecipeGenerationErrorResponse(
        error=RecipeGenerationErrorBody(
            code=code,
            message=message,
            details=RecipeGenerationErrorDetails(generation=generation, errors=violations),
        )
    )
    return GenerationError(status_code, body)


def _trace(result: str, generation: ProviderCallInfo) -> None:
    # Solo metadatos: el contexto y la respuesta los persiste el backend en ai_generation.
    logger.info(
        "recipe_proposal result=%s provider=%s model=%s template_version=%s duration_ms=%d "
        "input_tokens=%s output_tokens=%s reasoning_tokens=%s",
        result,
        generation.provider,
        generation.model,
        generation.template_version,
        generation.duration_ms,
        generation.input_tokens,
        generation.output_tokens,
        generation.reasoning_tokens,
    )
