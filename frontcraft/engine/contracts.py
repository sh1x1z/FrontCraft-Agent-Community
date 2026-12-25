"""Read and normalize the supported subset of OpenAPI contracts."""

from __future__ import annotations

import re
from typing import Any


class ContractError(ValueError):
    """An invalid or unsupported contract location, identified by its JSON Pointer."""

    def __init__(self, message: str, path: str) -> None:
        super().__init__(f"{message} at {path}")
        self.path = path


def _pointer(parts: list[str]) -> str:
    escaped = [str(part).replace("~", "~0").replace("/", "~1") for part in parts]
    return "#/" + "/".join(escaped)


def _resolve_reference(document: dict[str, Any], value: Any, source: list[str], stack: tuple[str, ...] = ()) -> Any:
    if isinstance(value, list):
        return [_resolve_reference(document, item, source + [str(index)], stack) for index, item in enumerate(value)]
    if not isinstance(value, dict):
        return value

    reference = value.get("$ref")
    if reference is not None:
        reference_path = source + ["$ref"]
        if not isinstance(reference, str) or not reference.startswith("#/"):
            raise ContractError("Only local OpenAPI references are supported", _pointer(reference_path))
        if reference in stack:
            raise ContractError("Circular OpenAPI reference is not supported", _pointer(reference_path))

        target: Any = document
        for segment in reference[2:].split("/"):
            key = segment.replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or key not in target:
                raise ContractError("OpenAPI reference does not exist", _pointer(reference_path))
            target = target[key]
        resolved = _resolve_reference(document, target, reference_path, stack + (reference,))
        if not isinstance(resolved, dict):
            raise ContractError("OpenAPI reference must resolve to an object", _pointer(reference_path))
        siblings = {key: item for key, item in value.items() if key != "$ref"}
        if siblings:
            resolved = {**resolved, **_resolve_reference(document, siblings, source, stack)}
        return resolved

    return {
        key: _resolve_reference(document, item, source + [key], stack)
        for key, item in value.items()
    }



def _source_schema_path(
    document: dict[str, Any], schema: dict[str, Any], pointer: list[str], stack: tuple[str, ...] = ()
) -> dict[str, str]:
    """Map resolved schema paths back to the OpenAPI locations that define them."""
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/"):
        if reference in stack:
            return {"": reference}
        target: Any = document
        target_parts = []
        for segment in reference[2:].split("/"):
            decoded = segment.replace("~1", "/").replace("~0", "~")
            target_parts.append(decoded)
            target = target[decoded]
        schema = target
        pointer = target_parts

    sources = {"": _pointer(pointer)}
    if not isinstance(schema, dict):
        return sources

    for property_name, child in schema.get("properties", {}).items():
        if isinstance(child, dict):
            child_pointer = pointer + ["properties", property_name]
            child_sources = _source_schema_path(document, child, child_pointer, stack + ((reference,) if isinstance(reference, str) else ()))
            prefix = "/properties/" + property_name.replace("~", "~0").replace("/", "~1")
            sources.update({prefix + key: value for key, value in child_sources.items()})

    items = schema.get("items")
    if isinstance(items, dict):
        child_sources = _source_schema_path(document, items, pointer + ["items"], stack + ((reference,) if isinstance(reference, str) else ()))
        sources.update({"/items" + key: value for key, value in child_sources.items()})
    return sources

def _successful_response(operation: dict[str, Any], operation_path: list[str]) -> tuple[str, dict[str, Any]]:
    responses = operation.get("responses")
    if not isinstance(responses, dict):
        raise ContractError("GET operation has no responses", _pointer(operation_path + ["responses"]))

    for status in ("200", *sorted(key for key in responses if re.fullmatch(r"2\d\d", str(key)))):
        response = responses.get(status)
        if not isinstance(response, dict):
            continue
        content = response.get("content")
        if not isinstance(content, dict):
            continue
        media_type = "application/json" if "application/json" in content else next(
            (name for name in content if name.endswith("+json")), None
        )
        if media_type is None:
            continue
        media = content[media_type]
        schema = media.get("schema") if isinstance(media, dict) else None
        if isinstance(schema, dict):
            return status, schema

    raise ContractError("GET operation has no JSON success response schema", _pointer(operation_path + ["responses"]))


def parse_openapi_contract(document: dict[str, Any]) -> dict[str, Any]:
    """Extract GET operations and resolve supported local references."""
    if not isinstance(document, dict):
        raise ContractError("OpenAPI document must be an object", "#")

    version = document.get("openapi")
    if not isinstance(version, str) or re.fullmatch(r"3\.0\.\d+", version) is None:
        raise ContractError("Only OpenAPI 3.0.x is supported", "#/openapi")

    paths = document.get("paths")
    if not isinstance(paths, dict):
        raise ContractError("OpenAPI paths must be an object", "#/paths")

    operations: dict[str, Any] = {}
    for route, path_item in paths.items():
        if not isinstance(path_item, dict):
            raise ContractError("Path item must be an object", _pointer(["paths", route]))
        for method, operation in path_item.items():
            if method.lower() != "get":
                continue
            operation_path = ["paths", route, method]
            if not isinstance(operation, dict):
                raise ContractError("GET operation must be an object", _pointer(operation_path))
            operation_id = operation.get("operationId")
            if not isinstance(operation_id, str) or not operation_id.strip():
                raise ContractError("GET operation requires operationId", _pointer(operation_path + ["operationId"]))
            if operation_id in operations:
                raise ContractError("Duplicate operationId", _pointer(operation_path + ["operationId"]))

            merged_parameters: dict[tuple[str, str], tuple[dict[str, Any], list[str]]] = {}
            for source_name, source_value in (("parameters", path_item.get("parameters", [])), ("parameters", operation.get("parameters", []))):
                if not isinstance(source_value, list):
                    raise ContractError("Parameters must be an array", _pointer(operation_path + [source_name]))
                for index, parameter in enumerate(source_value):
                    parameter_path = operation_path + [source_name, str(index)]
                    if not isinstance(parameter, dict):
                        raise ContractError("Parameter must be an object", _pointer(parameter_path))
                    resolved_parameter = _resolve_reference(document, parameter, parameter_path)
                    name, location = resolved_parameter.get("name"), resolved_parameter.get("in")
                    schema = resolved_parameter.get("schema")
                    if not isinstance(name, str) or not isinstance(location, str) or not isinstance(schema, dict):
                        raise ContractError("Parameter requires name, in, and schema", _pointer(parameter_path))
                    merged_parameters[(name, location)] = (resolved_parameter, parameter_path)

            normalized_parameters = []
            for parameter, parameter_path in merged_parameters.values():
                normalized_parameters.append({
                    "name": parameter["name"],
                    "in": parameter["in"],
                    "required": bool(parameter.get("required", False)),
                    "source_pointer": _pointer(parameter_path),
                    "schema": _resolve_reference(document, parameter["schema"], parameter_path + ["schema"]),
                })

            response_status, response_schema = _successful_response(operation, operation_path)
            response = operation["responses"][response_status]
            content = response["content"]
            media_type = "application/json" if "application/json" in content else next(
                name for name in content if name.endswith("+json")
            )
            response_schema_pointer = operation_path + ["responses", response_status, "content", media_type, "schema"]
            resolved_response_schema = _resolve_reference(
                document,
                response_schema,
                response_schema_pointer,
            )
            operations[operation_id] = {
                "method": "GET",
                "path": route,
                "parameters": normalized_parameters,
                "response_status": response_status,
                "source_pointer": _pointer(operation_path),
                "response_schema_sources": _source_schema_path(document, response_schema, response_schema_pointer),
                "response_schema": resolved_response_schema,
            }

    return {"version": version, "operations": operations}
