"""JSON Schema de la salida estructurada que se le pide al proveedor.

Se deriva del contrato de cada propuesta (`PlanProposal`, `RecipeProposal`) y se reduce al subconjunto que aceptan los dos
proveedores en modo estricto: sin `$ref`, uniones como `anyOf`, todas las propiedades
requeridas (las opcionales admiten `null`) y sin títulos ni descripciones, así lo único
que instruye al modelo es la plantilla versionada.

Lo que se descarta (largos de texto, patrón de los códigos) lo sigue exigiendo la
validación estricta del servicio: el esquema guía al modelo, no reemplaza al contrato.
"""

from dataclasses import dataclass

from pydantic import BaseModel

from app.schemas.plan_proposal import PlanProposal
from app.schemas.recipe_proposal import RecipeProposal

_KEPT = {"type", "additionalProperties", "enum", "minItems", "maxItems"}


@dataclass(frozen=True)
class OutputFormat:
    """Qué se le pide al proveedor: el nombre del formato y el modelo del que sale."""

    name: str
    model: type[BaseModel]


PLAN_PROPOSAL = OutputFormat("plan_proposal", PlanProposal)
RECIPE_PROPOSAL = OutputFormat("recipe_proposal", RecipeProposal)


def response_schema(output_format: OutputFormat = PLAN_PROPOSAL, exclude: frozenset[str] = frozenset()) -> dict:
    """`exclude`: palabras clave que un proveedor no acepta, además de las descartadas."""
    schema = output_format.model.model_json_schema()
    return _strict(schema, schema.get("$defs", {}), _KEPT - exclude)


def _strict(node: dict, defs: dict, kept: set[str]) -> dict:
    if "$ref" in node:
        return _strict(defs[node["$ref"].removeprefix("#/$defs/")], defs, kept)

    result = {}
    for key, value in node.items():
        if key in ("anyOf", "oneOf"):
            result["anyOf"] = [_strict(option, defs, kept) for option in value]
        elif key == "const":
            result["enum"] = [value]
        elif key == "properties":
            result["properties"] = {name: _strict(prop, defs, kept) for name, prop in value.items()}
            result["required"] = list(value)
        elif key == "items":
            result["items"] = _strict(value, defs, kept)
        elif key in kept:
            result[key] = value
    if result.get("type") == "object":
        result["additionalProperties"] = False
    return result


RESPONSE_SCHEMA = response_schema()
