"""Marcas de cita y notas que el modelo deja en los textos del paciente (T51, T96, DA-59).

Las citas van solo en `citations` (DA-55), y la plantilla lo pide, pero el modelo deja
marcas ("[1]", "[citation]", "【citation】", "(F1.3–F1.5)"), notas sobre su propia salida
("[sic]", "[Not allowed?]", "[No incluir esta marca en el texto final]") y el token
interno del proveedor. Llegarían al plan del paciente, así que se quitan de la propuesta
validada. La respuesta cruda de la traza las conserva.

Solo se quitan formas conocidas, vistas en las respuestas guardadas. Ante la duda, el
texto queda: una nota de más la borra el nutricionista, y una recomendación borrada no la
ve nadie. Por eso las notas breves son una lista cerrada, y un código de fragmento dentro
de una oración con contenido ("F4.1 respalda prestar atención al calcio") no se toca.

También se corrige "Tratà" por "Tratá", el único error de tilde que repite el modelo.
"""

import re

from app.schemas.generation import ContractViolation
from app.schemas.plan_proposal import PlanProposal, ProposedMeal

TEXT_FIELDS = (
    "situational_diagnosis",
    "introduction",
    "objectives",
    "general_recommendations",
    "contextual_recommendations",
    "thematic_recommendations",
)

# Un código de fragmento, con o sin oración y rango: "F2", "F2.1", "F4.4-5", "F1.3–F1.5".
_CODE = r"F\d{1,2}(?:\.\d{1,2})?(?:\s*[–-]\s*F?\d{1,2}(?:\.\d{1,2})?)?"
_SEPARATOR = r"\s*(?:[,;]|\b[ye]\b)\s*"
_CODES = rf"{_CODE}(?:{_SEPARATOR}(?:{_CODE}|\d{{1,2}}(?:\.\d{{1,2}})?\b))*"
_SENTENCE_NUMBERS = rf"\s*[,;:]?\s*oraci(?:ón|ones)\s+\d+(?:{_SEPARATOR}\d+)*"
_SENTENCE_START = r"(?:^|(?<=[.!?]\s))"
_SENTENCE_END = r"(?=\s*$|\s+(?-i:[A-ZÁÉÍÓÚÑ¿¡]))"

_PATTERNS = [
    # Token del proveedor: "\ue200cite\ue202turn0search0\ue201", y lo que quede suelto.
    r"\ue200[^\ue201]*\ue201",
    r"[\ue200-\ue2ff]",
    # Corchetes que el español no usa: "【citation】", "【4:0†source】", "〔〕".
    r"【[^】\n]*】",
    r"〔[^〕\n]*〕",
    # Corchetes vacíos.
    r"\[\]",
    # Números: "[1]", "[1, 2]", "[3-5]".
    r"\[\s*\d+(?:\s*[,;–-]\s*\d+)*\s*\]",
    # Códigos: "[F2]", "(F2.1)", "[F4.4–F4.5; F7.4–F7.5]", "(F1; oraciones 4 y 5)".
    rf"[\[(]\s*{_CODES}(?:{_SENTENCE_NUMBERS})?\s*[\])]",
    # Notas sobre las citas: "[citation removed]", "[No va texto de citas dentro del texto]".
    # Por inicio de palabra: "[solicitá…]" no es una nota sobre citas, y "[fuente de
    # calcio]" tampoco.
    r"\[[^\]\n]*\b(?:cit|corchete|mark|source|fuentes?\b(?!\s+de\b))[^\]\n]*\]{1,2}",
    # Entre paréntesis, solo frases que no pueden ser del plan: "(citas médicas)" queda.
    r"\([^)\n]*\b(?:citas?\s+textual|marcas?\s+de\s+cita|citation)[^)\n]*\)",
    # Notas sobre la salida: "[No incluir esta marca en el texto final]". "Marca" sola no
    # alcanza: "[No se incluyen marcas ni productos específicos.]" habla de productos.
    r"\[[^\]\n]*\b(?:(?:incluir|insertar)\s+esta\s+marca|(?:texto|salida|respuesta|versión)\s+final)\b[^\]\n]*\]",
    # Notas breves, lista cerrada: "[sic]", "[Oops]", "[Not allowed?]".
    r"\[\s*(?:sic|oops|no|remove|not\s+allowed)\s*[.!?]*\s*\]",
    # Una oración que solo tiene códigos, o que solo dice qué respaldan: "F1.2 y F1.3",
    # "F5.3, F5.4 y F5.5 respaldan estas elecciones."
    rf"{_SENTENCE_START}{_CODES}\.?{_SENTENCE_END}",
    rf"{_SENTENCE_START}{_CODES}\s+respaldan?\s+(?:est[ao]s?|las?)\s+(?:recomendaci|elecci|indicaci)[^.,;:!?\n]*(?:\.|$)",
    rf"{_SENTENCE_START}citations?\s+pertinentes?(?:\.|$)",
    # Un código como etiqueta de una recomendación, que queda: "F1.5: incluí frutas".
    r"(?<!\w)F\d{1,2}\.\d{1,2}:(?=\s)",
]
_MARKS = re.compile("|".join(_PATTERNS), re.IGNORECASE)
# Los espacios antes de la marca se van con ella: "texto [1]." queda "texto.". Si la
# oración ya terminaba antes de la marca, también se va el punto de después: "texto. [1]."
_MARK_WITH_SPACE = re.compile(
    rf"(?<=[.!?])(?:[ \t]*(?:{_MARKS.pattern}))+\.?|[ \t]*(?:{_MARKS.pattern})", re.IGNORECASE
)

# "Tratà de sostener tus horarios": 1 de cada 10 planes de la v17 (T96).
# Es un error del modelo: no está en las plantillas ni en el corpus.
_WRONG_ACCENT = re.compile(r"\b(trat)à\b", re.IGNORECASE)


def _fix_accent(text: str | None) -> str | None:
    return _WRONG_ACCENT.sub(r"\1á", text) if text else text


def strip_citation_marks(text: str) -> str:
    """El texto sin marcas de cita ni notas del modelo, y con "Tratá" bien escrito. El
    resto de las líneas sin marcas no cambia; una línea que solo tenía marcas desaparece."""
    text = _fix_accent(text)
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


def _with_fixed_accents(meal: ProposedMeal) -> ProposedMeal:
    options = [option.model_copy(update={"description": _fix_accent(option.description)}) for option in meal.options]
    return meal.model_copy(update={"instructions": _fix_accent(meal.instructions), "options": options})


def without_citation_marks(proposal: PlanProposal) -> tuple[PlanProposal, list[ContractViolation]]:
    """La propuesta con los seis textos limpios. Un texto que queda vacío es una salida
    inválida, como si hubiera llegado vacío. En las comidas solo se corrige la tilde: en
    las respuestas guardadas no hay marcas ni notas."""
    cleaned = {field: strip_citation_marks(getattr(proposal, field)) for field in TEXT_FIELDS}
    violations = [
        ContractViolation(loc=[field], msg="Texto vacío después de quitar las marcas y notas del modelo")
        for field, text in cleaned.items()
        if not text
    ]
    meals = [_with_fixed_accents(meal) for meal in proposal.meals]
    return proposal.model_copy(update={**cleaned, "meals": meals}), violations
