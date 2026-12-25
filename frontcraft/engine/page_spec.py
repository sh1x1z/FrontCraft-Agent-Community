"""Build a constrained Vue PageSpec from an OpenAPI contract and explicit mappings."""

from __future__ import annotations

from typing import Any


class PageSpecError(ValueError):
    """A PageSpec mapping error, identified by its mapping JSON Pointer."""

    def __init__(self, message: str, path: str, *, status_values: list[str] | None = None) -> None:
        super().__init__(f"{message} at {path}")
        self.path = path
        self.status_values = status_values


_DEFAULT_PAGE = {
    "id": "documents",
    "title": "文档管理",
    "eyebrow": "知识库",
    "description": "按名称和状态筛选，查看文档解析结果。",
    "singular": "文档",
    "plural": "文档",
    "nameLabel": "文档名称",
    "updatedAtLabel": "更新时间",
    "statusLabel": "状态",
    "idLabel": "文档 ID",
    "reasonLabel": "失败原因",
    "detailEyebrow": "解析详情",
    "searchPlaceholder": "搜索文档名称…",
    "searchAction": "查询",
    "allStatuses": "全部状态",
    "operationLabel": "操作",
    "noReason": "暂无失败详情",
}


def default_page_presentation() -> dict[str, str]:
    """Return the fixed document presentation used by pre-page PageSpecs."""
    return dict(_DEFAULT_PAGE)


def normalize_page_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Add missing presentation metadata without mutating a historical spec."""
    if "page" in spec:
        return spec
    normalized: dict[str, Any] = {}
    for key, value in spec.items():
        normalized[key] = value
        if key == "pageId":
            normalized["page"] = default_page_presentation()
    if "page" not in normalized:
        normalized["page"] = default_page_presentation()
    return normalized


def _schema_at_path(schema: dict[str, Any], path: list[str], mapping_path: str) -> dict[str, Any]:
    current: Any = schema
    for segment in path:
        properties = current.get("properties") if isinstance(current, dict) else None
        if not isinstance(properties, dict) or segment not in properties:
            raise PageSpecError(f"Field path does not exist: {'.'.join(path)}", mapping_path)
        current = properties[segment]
    if not isinstance(current, dict):
        raise PageSpecError(f"Field path does not resolve to a schema: {'.'.join(path)}", mapping_path)
    return current


def _mapping_field_path(mapping: dict[str, Any], name: str) -> list[str]:
    value = mapping.get("fields", {}).get(name)
    if not isinstance(value, str) or not value:
        raise PageSpecError(f"Mapping for {name} is required", f"#/mapping/fields/{name}")
    return value.split(".")


def _manual_status_labels(options: Any, list_schema: dict[str, Any], detail_schema: dict[str, Any]) -> dict[str, str]:
    path = "#/mapping/status_options"
    if "enum" in list_schema or "enum" in detail_schema:
        raise PageSpecError("Status options cannot override an enum declared in the contract", path)
    if not isinstance(options, list) or not options:
        raise PageSpecError("Supply a non-empty status_options array when the contract has no status enum", path)
    status_type = list_schema.get("type")
    if status_type not in ("string", "integer") or detail_schema.get("type") != status_type:
        raise PageSpecError("List and detail status fields must share the same string or integer type", "#/mapping/fields/status")

    labels: dict[str, str] = {}
    for index, option in enumerate(options):
        item_path = f"{path}/{index}"
        if not isinstance(option, dict) or set(option) != {"value", "label"}:
            raise PageSpecError("Status option must have a value and a label", item_path)
        value, label = option["value"], option["label"]
        if status_type == "integer":
            if type(value) is not int or abs(value) > 2**53 - 1:
                raise PageSpecError("Status value must be a JavaScript-safe integer", item_path + "/value")
        elif not isinstance(value, str) or not value.strip() or value == "__proto__":
            raise PageSpecError("Status value must be a non-blank string other than __proto__", item_path + "/value")
        if not isinstance(label, str) or not label.strip():
            raise PageSpecError("Status label must be a non-blank string", item_path + "/label")
        # Selects use URL query strings; in particular integer 0 must not become the empty selection.
        key = str(value)
        if key in labels:
            raise PageSpecError("Status option value must be unique", item_path + "/value")
        labels[key] = label
    return labels


def build_page_spec(contract: dict[str, Any], mapping: dict[str, Any], layout: str = "split") -> dict[str, Any]:
    """Validate explicit contract bindings and create one fixed layout specification."""
    if layout not in {"split", "table-drawer"}:
        raise PageSpecError("Unsupported layout", "#/mapping/layout")

    operations = contract.get("operations", {})
    list_operation_id = mapping.get("list_operation")
    detail_operation_id = mapping.get("detail_operation")
    list_operation = operations.get(list_operation_id)
    detail_operation = operations.get(detail_operation_id)
    if not isinstance(list_operation, dict):
        raise PageSpecError("List operation does not exist", "#/mapping/list_operation")
    if not isinstance(detail_operation, dict):
        raise PageSpecError("Detail operation does not exist", "#/mapping/detail_operation")

    list_parameters = {(item["name"], item["in"]): item for item in list_operation.get("parameters", [])}
    detail_parameters = {(item["name"], item["in"]): item for item in detail_operation.get("parameters", [])}
    list_schema = list_operation.get("response_schema")
    detail_schema = detail_operation.get("response_schema")
    if not isinstance(list_schema, dict) or not isinstance(detail_schema, dict):
        raise PageSpecError("Selected operations require response schemas", "#/mapping")

    records_path = mapping.get("records_path")
    if not isinstance(records_path, list) or not records_path or not all(isinstance(item, str) for item in records_path):
        raise PageSpecError("Records path must be a non-empty field path", "#/mapping/records_path")
    records_schema = _schema_at_path(list_schema, records_path, "#/mapping/records_path")
    if records_schema.get("type") != "array" or not isinstance(records_schema.get("items"), dict):
        raise PageSpecError("Records path must point to an array", "#/mapping/records_path")
    item_schema = records_schema["items"]

    total_path = mapping.get("total_path")
    if not isinstance(total_path, list) or not total_path or not all(isinstance(item, str) for item in total_path):
        raise PageSpecError("Total path must be a non-empty field path", "#/mapping/total_path")
    total_schema = _schema_at_path(list_schema, total_path, "#/mapping/total_path")
    if total_schema.get("type") != "integer":
        raise PageSpecError("Total path must point to an integer", "#/mapping/total_path")

    pagination = mapping.get("pagination")
    if not isinstance(pagination, dict):
        raise PageSpecError("Pagination mapping is required", "#/mapping/pagination")
    for role in ("page", "size"):
        parameter_name = pagination.get(role)
        parameter = list_parameters.get((parameter_name, "query"))
        if not isinstance(parameter, dict):
            raise PageSpecError(f"Query parameter {parameter_name!r} is not declared", f"#/mapping/pagination/{role}")
        if parameter["schema"].get("type") != "integer":
            raise PageSpecError(f"Pagination parameter {parameter_name!r} must be an integer", f"#/mapping/pagination/{role}")

    bindings: dict[str, str] = {}
    field_schemas: dict[str, dict[str, Any]] = {}
    field_sources: dict[str, str] = {}
    for field_name in ("id", "name", "status", "updatedAt", "errorMessage"):
        if field_name not in mapping.get("fields", {}):
            if field_name == "errorMessage":
                continue
            raise PageSpecError(f"Mapping for {field_name} is required", f"#/mapping/fields/{field_name}")
        field_path = _mapping_field_path(mapping, field_name)
        list_field_schema = _schema_at_path(item_schema, field_path, f"#/mapping/fields/{field_name}")
        detail_field_schema = _schema_at_path(detail_schema, field_path, f"#/mapping/fields/{field_name}")
        if field_name == "status":
            detail_status_schema = detail_field_schema
        bindings[field_name] = ".".join(field_path)
        field_schemas[field_name] = list_field_schema
        schema_prefix = ""
        for segment in records_path:
            schema_prefix += "/properties/" + segment.replace("~", "~0").replace("/", "~1")
        schema_prefix += "/items"
        schema_path = schema_prefix
        for segment in field_path:
            schema_path += "/properties/" + segment.replace("~", "~0").replace("/", "~1")
        field_sources[field_name] = list_operation.get("response_schema_sources", {}).get(schema_path, "")

    if field_schemas["id"].get("type") != "string":
        raise PageSpecError("Document ID must be a string", "#/mapping/fields/id")
    if "{id}" not in detail_operation.get("path", "") or ("id", "path") not in detail_parameters:
        raise PageSpecError("Detail operation must declare a path parameter named id", "#/mapping/detail_operation")

    status_schema = field_schemas["status"]
    manual_status = "status_options" in mapping or "enum" not in status_schema
    if manual_status:
        status_labels = _manual_status_labels(mapping.get("status_options"), status_schema, detail_status_schema)
    else:
        status_labels = mapping.get("status_labels")

    raw_filters = mapping.get("filters")
    if not isinstance(raw_filters, list):
        raise PageSpecError("Filters must be an array", "#/mapping/filters")
    filters = []
    for index, filter_mapping in enumerate(raw_filters):
        filter_path = f"#/mapping/filters/{index}"
        if not isinstance(filter_mapping, dict):
            raise PageSpecError("Filter mapping must be an object", filter_path)
        field_name = filter_mapping.get("field")
        field_schema = field_schemas.get(field_name)
        parameter_name = filter_mapping.get("parameter")
        parameter = list_parameters.get((parameter_name, "query"))
        if field_schema is None:
            raise PageSpecError(f"Filter field {field_name!r} is not mapped", filter_path + "/field")
        if parameter is None:
            raise PageSpecError(f"Query parameter {parameter_name!r} is not declared", filter_path + "/parameter")
        control = filter_mapping.get("control")
        if control not in {"text", "select"}:
            raise PageSpecError("Filter control must be text or select", filter_path + "/control")
        filter_spec = {
            "id": filter_mapping.get("id"),
            "field": field_name,
            "parameter": parameter_name,
            "control": control,
            "sourcePointer": parameter.get("source_pointer", ""),
        }
        manual_status_filter = manual_status and field_name == "status"
        if manual_status_filter:
            parameter_schema = parameter["schema"]
            if "enum" in parameter_schema:
                raise PageSpecError("Status options cannot override an enum declared in the contract", "#/mapping/status_options")
            if parameter_schema.get("type") != status_schema["type"]:
                raise PageSpecError("Status query parameter type must match the status field", filter_path + "/parameter")
        if control == "select":
            options = list(status_labels) if manual_status_filter else field_schema.get("enum")
            if not isinstance(options, list):
                raise PageSpecError("Select filter requires a declared enum", filter_path + "/field")
            filter_spec["options"] = options
        filters.append(filter_spec)

    if not manual_status:
        status_enum = status_schema.get("enum")
        if not isinstance(status_enum, list) or not isinstance(status_labels, dict) or set(status_labels) != set(status_enum):
            status_values = (list(dict.fromkeys(status_enum)) if isinstance(status_enum, list) and status_enum
                             and all(isinstance(value, str) for value in status_enum) else None)
            raise PageSpecError("Status labels must cover every declared status value", "#/mapping/status_labels",
                                status_values=status_values)

    page = default_page_presentation()
    configured_page = mapping.get("page", {})
    if not isinstance(configured_page, dict):
        raise PageSpecError("Page presentation must be an object", "#/mapping/page")
    page.update(configured_page)
    page_id = page.get("id")
    if not isinstance(page_id, str) or not page_id or not page_id.replace("-", "").isalnum():
        raise PageSpecError("Page ID must be a simple identifier", "#/mapping/page/id")
    for key, value in page.items():
        if not isinstance(value, str) or not value.strip():
            raise PageSpecError("Page presentation values must be non-empty strings", f"#/mapping/page/{key}")

    return {
        "schemaVersion": 1,
        "pageId": page_id,
        "page": page,
        "layout": layout,
        "compactBelow": 1024,
        "source": {"listOperation": list_operation_id, "detailOperation": detail_operation_id},
        "operationSources": {"list": list_operation.get("source_pointer", ""), "detail": detail_operation.get("source_pointer", "")},
        "fieldSources": field_sources,
        "api": {"listPath": list_operation["path"], "detailPath": detail_operation["path"]},
        "statusLabels": status_labels,
        "filters": filters,
        "pagination": {
            "recordsPath": ".".join(records_path),
            "totalPath": ".".join(total_path),
            "pageParameter": pagination["page"],
            "sizeParameter": pagination["size"],
        },
        "paginationSources": {
            role: list_parameters[(pagination[role], "query")].get("source_pointer", "")
            for role in ("page", "size")
        },
        "bindings": bindings,
        "detail": {"source": detail_operation_id, "param": "id", "compactMode": "drawer"},
        "states": ["loading", "ready", "empty", "error"],
    }
