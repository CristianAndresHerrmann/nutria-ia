from typing import Annotated

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.providers import get_provider
from app.providers.base import PlanProvider
from app.schemas.recipe_proposal import (
    RecipeGenerationErrorResponse,
    RecipeProposalRequest,
    RecipeProposalResponse,
)
from app.services.recipe_proposal import generate_recipe_proposal

router = APIRouter()


@router.post(
    "/recipe-proposals",
    response_model=RecipeProposalResponse,
    summary="Genera una propuesta de receta",
    description="Recibe el contexto anonimizado del paciente, la comida y los alimentos permitidos, y devuelve "
    "una receta cuyos ingredientes son códigos de esos alimentos, con cantidades en medidas caseras. No usa el "
    "RAG. La receta no está validada clínicamente: la valida el motor de reglas del backend y la revisa el "
    "profesional.",
    responses={
        502: {
            "model": RecipeGenerationErrorResponse,
            "description": "PROVIDER_ERROR (falla del proveedor) o INVALID_PROVIDER_OUTPUT (la respuesta no "
            "respeta el contrato, incluido un ingrediente no enviado o un método de cocción no permitido). "
            "Recuperable: se puede reintentar.",
        },
        504: {
            "model": RecipeGenerationErrorResponse,
            "description": "PROVIDER_TIMEOUT: el proveedor no respondió a tiempo. Recuperable: se puede reintentar.",
        },
    },
)
async def create_recipe_proposal(
    request: RecipeProposalRequest,
    provider: Annotated[PlanProvider, Depends(get_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    return await generate_recipe_proposal(request, provider, settings.provider_timeout_seconds)
