"""Generación de la propuesta de plan.

Recupera los fragmentos del corpus (DA-55), arma el prompt, llama al proveedor y
valida la respuesta contra el contrato, citas incluidas. No accede a la base operativa
ni aplica reglas clínicas: eso es del backend (DA-01). Si la recuperación falla, la
generación sigue sin fragmentos ni citas (`retrieval.status: unavailable`).
"""

import logging
import time

from pydantic import ValidationError

from app.errors import GenerationError
from app.prompts import (
    PLAN_PROPOSAL_TEMPLATE_VERSION,
    render_plan_prompt,
    uses_fragments,
)
from app.providers.base import (
    PlanProvider,
    ProviderFailureError,
    ProviderOutput,
    ProviderTimeoutError,
)
from app.schemas.generation import ContractViolation, GenerationErrorCode
from app.schemas.plan_proposal import (
    GenerationErrorBody,
    GenerationErrorDetails,
    GenerationErrorResponse,
    GenerationInfo,
    PlanProposal,
    PlanProposalRequest,
    PlanProposalResponse,
)
from app.schemas.recuperacion import RetrievalInfo
from app.services.citation_marks import without_citation_marks
from app.services.generation import (
    ERRORS,
    call_data,
    contract_violations,
    with_timeout,
)
from app.services.recuperacion import Recuperador, desde_solicitud_de_plan

logger = logging.getLogger(__name__)


async def generate_plan_proposal(
    request: PlanProposalRequest,
    provider: PlanProvider,
    timeout_seconds: float,
    recuperador: Recuperador,
    template_version: str = PLAN_PROPOSAL_TEMPLATE_VERSION,
) -> PlanProposalResponse:
    # La recuperación tiene su propio tope (RAG_TIMEOUT_SECONDS) y nunca lanza: una falla
    # queda en `retrieval` y la generación sigue sin fragmentos.
    if uses_fragments(template_version):
        retrieval = await recuperador.recuperar(desde_solicitud_de_plan(request))
    else:
        retrieval = recuperador.deshabilitada()
    fragments = retrieval.fragments
    prompt = render_plan_prompt(request, template_version, fragments)
    started = time.perf_counter()

    try:
        output = await with_timeout(provider.generate(prompt, request, fragments), timeout_seconds)
    except ProviderTimeoutError:
        raise _error(
            GenerationErrorCode.provider_timeout, _generation(provider, template_version, started, retrieval)
        ) from None
    except ProviderFailureError:
        raise _error(
            GenerationErrorCode.provider_error, _generation(provider, template_version, started, retrieval)
        ) from None

    generation = _generation(provider, template_version, started, retrieval, output)
    try:
        proposal = PlanProposal.model_validate_json(output.text, strict=True)
    except ValidationError as exc:
        raise _error(
            GenerationErrorCode.invalid_provider_output, generation, contract_violations(exc)
        ) from None

    # Las marcas de cita y las notas del modelo se quitan antes de validar el resto: un
    # texto que solo tenía eso queda vacío y es una salida inválida. `raw_response` las conserva.
    proposal, violations = without_citation_marks(proposal)
    violations += proposal.violations_against(request, fragments)
    if violations:
        raise _error(GenerationErrorCode.invalid_provider_output, generation, violations)

    _trace("success", generation)
    return PlanProposalResponse(proposal=proposal, generation=generation)


def _generation(
    provider: PlanProvider,
    template_version: str,
    started: float,
    retrieval: RetrievalInfo,
    output: ProviderOutput | None = None,
) -> GenerationInfo:
    return GenerationInfo(**call_data(provider, template_version, started, output), retrieval=retrieval)


def _error(
    code: GenerationErrorCode, generation: GenerationInfo, violations: list[ContractViolation] | None = None
) -> GenerationError:
    _trace(code.value, generation)
    status_code, message = ERRORS[code]
    body = GenerationErrorResponse(
        error=GenerationErrorBody(
            code=code,
            message=message,
            details=GenerationErrorDetails(generation=generation, errors=violations),
        )
    )
    return GenerationError(status_code, body)


def _trace(result: str, generation: GenerationInfo) -> None:
    # Solo metadatos: el contexto enviado y la respuesta los persiste el backend en
    # ai_generation, junto al plan. De la recuperación, sin las consultas.
    retrieval = generation.retrieval
    logger.info(
        "plan_proposal result=%s provider=%s model=%s template_version=%s duration_ms=%d "
        "input_tokens=%s output_tokens=%s reasoning_tokens=%s "
        "retrieval_status=%s retrieval_reason=%s retrieval_fragments=%d retrieval_ms=%d",
        result,
        generation.provider,
        generation.model,
        generation.template_version,
        generation.duration_ms,
        generation.input_tokens,
        generation.output_tokens,
        generation.reasoning_tokens,
        retrieval.status.value,
        retrieval.reason.value if retrieval.reason else None,
        len(retrieval.fragments),
        retrieval.duration_ms,
    )
