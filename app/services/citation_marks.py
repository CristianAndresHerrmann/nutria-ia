"""Marcas de cita que el modelo deja en los textos del paciente (T51, DA-59).

Las citas van solo en `citations` (DA-55), y la plantilla lo pide, pero en la
medición de T51 el modelo dejó marcas en 8 de 74 propuestas con la v10 y en 5 de 80
con la v11: "[1]", "[citation]", "【citation】", notas como "[citation removed]" y el
token interno del proveedor. Llegarían al plan del paciente, así que se quitan de la
propuesta validada. La respuesta cruda de la traza las conserva.

Solo se quita lo que tiene forma de marca: números o códigos de fragmento entre
corchetes, los corchetes de ancho completo, el token del proveedor y los corchetes que
hablan de citas o fuentes. Un texto entre corchetes que no habla de citas queda.
"""

import re

from app.schemas.generation import ContractViolation
from app.schemas.plan_proposal import PlanProposal

TEXT_FIELDS = (
    "situational_diagnosis",
    "introduction",
    "objectives",
    "general_recommendations",
    "contextual_recommendations",
    "thematic_recommendations",
)

_PATTERNS = [
    # Token del proveedor: "\ue200cite\ue202turn0search0\ue201", y lo que quede suelto.
    r"\ue200[^\ue201]*\ue201",
    r"[\ue200-\ue2ff]",
    # Corchetes de ancho completo: "【citation】", "【4:0†source】".
    r"【[^】\n]*】",
    # Números: "[1]", "[1, 2]", "[3-5]".
    r"\[\s*\d+(?:\s*[,;–-]\s*\d+)*\s*\]",
    # Códigos de fragmento: "[F2]", "(F2.1)", "[F1.2, F3]".
    r"[\[(]\s*F\d+(?:\.\d+)?(?:\s*[,;]\s*F?\d+(?:\.\d+)?)*\s*[\])]",
    # Notas sobre las citas: "[citation removed]", "[No va texto de citas dentro del texto]".
    # Por inicio de palabra: "[solicitá…]" no es una nota sobre citas.
    r"\[[^\]\n]*\b(?:cit|corchete|mark|fuente|source)[^\]\n]*\]",
]
_MARKS = re.compile("|".join(_PATTERNS), re.IGNORECASE)
# Los espacios antes de la marca se van con ella: "texto [1]." queda "texto.".
_MARK_WITH_SPACE = re.compile(rf"[ \t]*(?:{_MARKS.pattern})", re.IGNORECASE)


def strip_citation_marks(text: str) -> str:
    """El texto sin marcas de cita. Las líneas sin marcas no cambian; una línea que solo
    tenía marcas desaparece."""
    lines = []
    for line in text.split("\n"):
        if not _MARKS.search(line):
            lines.append(line)
            continue
        indent = line[: len(line) - len(line.lstrip(" \t"))]
        cleaned = _MARK_WITH_SPACE.sub("", line).strip(" \t")
        if cleaned:
            lines.append(indent + cleaned)
    return "\n".join(lines).strip()


def without_citation_marks(proposal: PlanProposal) -> tuple[PlanProposal, list[ContractViolation]]:
    """La propuesta con los seis textos limpios. Un texto que queda vacío es una salida
    inválida, como si hubiera llegado vacío."""
    cleaned = {field: strip_citation_marks(getattr(proposal, field)) for field in TEXT_FIELDS}
    violations = [
        ContractViolation(loc=[field], msg="Texto vacío después de quitar las marcas de cita")
        for field, text in cleaned.items()
        if not text
    ]
    return proposal.model_copy(update=cleaned), violations
