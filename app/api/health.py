from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from app.providers import get_provider
from app.providers.base import PlanProvider
from app.schemas.health import HealthResponse
from app.services.recuperacion import Recuperador, get_recuperador

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Verifica que el servicio responde",
    description="Informa el proveedor y el modelo configurados, sin llamar al proveedor: el smoke test del CD "
    "falla si en staging corre el simulado (`fake`). Informa también el estado del RAG: la base del corpus, el "
    "modelo de embeddings y la cantidad de fragmentos de la versión vigente.",
)
async def get_health(
    provider: Annotated[PlanProvider, Depends(get_provider)],
    recuperador: Annotated[Recuperador, Depends(get_recuperador)],
):
    return {
        "status": "ok",
        "service": "nutria-ia",
        "provider": provider.name,
        "model": provider.model,
        "timestamp": datetime.now(UTC).isoformat(),
        "rag": asdict(await recuperador.estado()),
    }
