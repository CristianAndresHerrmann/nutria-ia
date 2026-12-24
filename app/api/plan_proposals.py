from typing import Annotated

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.providers import get_provider
from app.providers.base import PlanProvider
from app.schemas.plan_proposal import (
    GenerationErrorResponse,
    PlanProposalRequest,
    PlanProposalResponse,
)
from app.services.plan_proposal import generate_plan_proposal
from app.services.recuperacion import Recuperador, get_recuperador

router = APIRouter()


@router.post(
    "/plan-proposals",
    response_model=PlanProposalResponse,
    summary="Genera una propuesta de plan alimentario",
    description="Recibe el contexto anonimizado del paciente y devuelve una propuesta por tipo de comida, "
    "con opciones e ítems que referencian el catálogo enviado. Recupera fragmentos de las guías del corpus "
    "con las patologías, la categoría de objetivo y las comidas (nunca con texto libre), y las afirmaciones "
    "clínicas del diagnóstico situacional y de las recomendaciones contextuales citan esos fragmentos "
    "(`proposal.citations`, `generation.retrieval`). Si la recuperación falla, la propuesta sale sin citas. "
    "La propuesta no está validada clínicamente: la valida el motor de reglas del backend y la revisa el "
    "profesional.",
    responses={
        502: {
            "model": GenerationErrorResponse,
            "description": "PROVIDER_ERROR (falla del proveedor) o INVALID_PROVIDER_OUTPUT (la respuesta no "
            "respeta el contrato, incluida una cita a un fragmento no enviado o a una oración que no existe). "
            "Recuperable: se puede reintentar.",
        },
        504: {
            "model": GenerationErrorResponse,
            "description": "PROVIDER_TIMEOUT: el proveedor no respondió a tiempo. Recuperable: se puede reintentar.",
        },
    },
)
async def create_plan_proposal(
    request: PlanProposalRequest,
    provider: Annotated[PlanProvider, Depends(get_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
    recuperador: Annotated[Recuperador, Depends(get_recuperador)],
):
    return await generate_plan_proposal(
        request, provider, settings.provider_timeout_seconds, recuperador, settings.plan_template
    )
