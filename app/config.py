import os
from dataclasses import dataclass, field
from functools import cache

from app.prompts import PLAN_PROPOSAL_TEMPLATE_VERSION


@dataclass(frozen=True)
class Settings:
    ai_provider: str
    provider_timeout_seconds: float
    fake_provider_scenario: str
    ai_model: str | None = None
    ai_reasoning_level: str = "low"
    plan_template: str = PLAN_PROPOSAL_TEMPLATE_VERSION
    # RAG (DA-55, punto 5). RAG_ENABLED=false existe solo para medir sin RAG con la
    # misma plantilla; no se usa en staging.
    rag_enabled: bool = True
    rag_timeout_seconds: float = 3.0
    # Fuera del repr: un log de la configuración nunca imprime una clave (RNF-06).
    gemini_api_key: str | None = field(default=None, repr=False)
    openai_api_key: str | None = field(default=None, repr=False)
    # Lleva la contraseña del rol de solo lectura de nutria_rag.
    rag_database_url: str | None = field(default=None, repr=False)


@cache
def get_settings() -> Settings:
    return Settings(
        ai_provider=os.environ.get("AI_PROVIDER", "fake"),
        provider_timeout_seconds=float(os.environ.get("AI_PROVIDER_TIMEOUT_SECONDS", "25")),
        fake_provider_scenario=os.environ.get("FAKE_PROVIDER_SCENARIO", "ok"),
        # `or None`: en el .env una variable sin valor llega como cadena vacía.
        ai_model=os.environ.get("AI_MODEL") or None,
        ai_reasoning_level=os.environ.get("AI_REASONING_LEVEL") or "low",
        plan_template=os.environ.get("AI_PLAN_TEMPLATE") or PLAN_PROPOSAL_TEMPLATE_VERSION,
        gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
        openai_api_key=os.environ.get("OPENAI_API_KEY") or None,
        rag_enabled=_flag(os.environ.get("RAG_ENABLED"), default=True),
        rag_timeout_seconds=float(os.environ.get("RAG_TIMEOUT_SECONDS") or "3"),
        rag_database_url=os.environ.get("RAG_DATABASE_URL") or None,
    )


def _flag(value: str | None, default: bool) -> bool:
    if not value:
        return default
    if value.strip().lower() in ("true", "1"):
        return True
    if value.strip().lower() in ("false", "0"):
        return False
    raise ValueError(f"Valor booleano inválido: {value!r} (true o false)")
