"""Plantillas de prompt versionadas.

Cada versión es un archivo en templates/ que no se edita una vez publicado: un
cambio de texto es una versión nueva. tests/test_prompts.py guarda el hash de cada
una y falla si el texto cambia sin cambiar la versión. Desde la v10 la plantilla lleva
también `$fragments`, la bibliografía que trae la recuperación (DA-55).
"""

from collections.abc import Sequence
from pathlib import Path
from string import Template

from app.schemas.plan_proposal import PlanProposalRequest
from app.schemas.recuperacion import RetrievedFragment

TEMPLATES_DIR = Path(__file__).parent / "templates"

# La versión por defecto. AI_PLAN_TEMPLATE elige otra publicada, para comparar
# plantillas sin desplegar código (T41); la traza registra la que se usó.
PLAN_PROPOSAL_TEMPLATE_VERSION = "plan_proposal_v10"

# Lo que dice la sección de bibliografía cuando no hay fragmentos (vacía, deshabilitada
# o caída): la plantilla pide entonces la regla de la v9, sin afirmaciones clínicas.
NO_FRAGMENTS = "No hay fragmentos para esta propuesta."


def load_template(version: str) -> str:
    # Normaliza los fines de línea: el checkout en Windows puede convertirlos a CRLF.
    return (TEMPLATES_DIR / f"{version}.txt").read_text(encoding="utf-8").replace("\r\n", "\n")


def require_template(version: str) -> str:
    if not (TEMPLATES_DIR / f"{version}.txt").is_file():
        raise ValueError(f"AI_PLAN_TEMPLATE no es una plantilla publicada: {version!r}")
    return version


def uses_fragments(version: str) -> bool:
    """Si la plantilla lleva la bibliografía recuperada (desde la v10, DA-55). Con una
    anterior no se recupera nada: el prompt no tendría dónde mostrarlo."""
    return "$fragments" in load_template(version)


def render_fragments(fragments: Sequence[RetrievedFragment]) -> str:
    """Cada fragmento con su código, su obra y su página, y sus oraciones numeradas
    (`F3.1`, `F3.2`…), las mismas que ve el profesional en la cita."""
    if not fragments:
        return NO_FRAGMENTS
    blocks = []
    for fragment in fragments:
        lines = [f"{fragment.code} · {fragment.title} ({fragment.organization}, {fragment.year}), p. {fragment.page}"]
        lines += [
            f"{fragment.code}.{number} {' '.join(sentence.split())}"
            for number, sentence in enumerate(fragment.sentences, start=1)
        ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def render_plan_prompt(
    request: PlanProposalRequest,
    version: str = PLAN_PROPOSAL_TEMPLATE_VERSION,
    fragments: Sequence[RetrievedFragment] = (),
) -> str:
    # `substitute` ignora las claves que la plantilla no usa: hasta la v9 no hay
    # `$fragments`, y el prompt queda igual que antes.
    template = Template(load_template(version))
    return template.substitute(context=request.model_dump_json(indent=2), fragments=render_fragments(fragments))
