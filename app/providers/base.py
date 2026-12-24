from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.providers.schema import PLAN_PROPOSAL, OutputFormat
from app.schemas.plan_proposal import PlanProposalRequest
from app.schemas.recipe_proposal import RecipeProposalRequest
from app.schemas.recuperacion import RetrievedFragment


@dataclass(frozen=True)
class ProviderOutput:
    text: str
    input_tokens: int | None = None
    # Incluye los de razonamiento: se facturan como salida.
    output_tokens: int | None = None
    # La parte de output_tokens que el modelo usó para razonar antes de responder.
    reasoning_tokens: int | None = None


class ProviderError(Exception):
    """Falla de la llamada al proveedor. El servicio la traduce a un error controlado."""


class ProviderTimeoutError(ProviderError):
    pass


class ProviderFailureError(ProviderError):
    pass


class PlanProvider(Protocol):
    """Interfaz común de generación: cambiar de proveedor queda acotado a una
    implementación nueva y a la configuración (riesgo 5).

    `output_format` dice qué se genera: el plan o una receta (T69).

    Un proveedor real usa solo `prompt`, que ya trae los fragmentos; `request` y
    `fragments` son para el simulado, que arma la propuesta y sus citas a partir del
    contexto ya validado.
    """

    name: str
    model: str

    async def generate(
        self,
        prompt: str,
        request: PlanProposalRequest | RecipeProposalRequest,
        fragments: Sequence[RetrievedFragment] = (),
        output_format: OutputFormat = PLAN_PROPOSAL,
    ) -> ProviderOutput: ...
