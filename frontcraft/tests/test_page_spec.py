import unittest

try:
    from engine.page_spec import PageSpecError, build_page_spec
except ImportError:
    PageSpecError = RuntimeError
    build_page_spec = None

try:
    from engine.contracts import parse_openapi_contract
except ImportError:
    parse_openapi_contract = None

from test_contracts import OPENAPI_DOCUMENT


MAPPING = {
    "list_operation": "listDocuments",
    "detail_operation": "getDocument",
    "records_path": ["items"],
    "total_path": ["total"],
    "pagination": {"page": "page", "size": "size"},
    "filters": [
        {"id": "nameFilter", "field": "name", "parameter": "name", "control": "text"},
        {"id": "statusFilter", "field": "status", "parameter": "status", "control": "select"},
    ],
    "status_labels": {"PENDING": "等待", "PROCESSING": "处理中", "READY": "完成", "FAILED": "失败"},
    "fields": {
        "id": "id",
        "name": "name",
        "status": "status",
        "updatedAt": "updatedAt",
        "errorMessage": "errorMessage",
    },
}


class BuildPageSpecTests(unittest.TestCase):
    def make_spec(self, mapping=MAPPING, layout="split"):
        self.assertTrue(callable(parse_openapi_contract), "OpenAPI parser is not implemented")
        self.assertTrue(callable(build_page_spec), "PageSpec builder is not implemented")
        return build_page_spec(parse_openapi_contract(OPENAPI_DOCUMENT), mapping, layout=layout)

    def test_builds_split_spec_with_explicit_operations_filters_and_responsive_detail(self):
        spec = self.make_spec()

        self.assertEqual(spec["schemaVersion"], 1)
        self.assertEqual(spec["layout"], "split")
        self.assertEqual(spec["compactBelow"], 1024)
        self.assertEqual(spec["source"], {"listOperation": "listDocuments", "detailOperation": "getDocument"})
        self.assertEqual(spec["filters"][1]["parameter"], "status")
        self.assertEqual(spec["filters"][1]["options"], ["PENDING", "PROCESSING", "READY", "FAILED"])
        self.assertEqual(spec["detail"], {"source": "getDocument", "param": "id", "compactMode": "drawer"})
        self.assertEqual(spec["bindings"]["errorMessage"], "errorMessage")
        self.assertEqual(spec.get("api"), {"listPath": "/api/documents", "detailPath": "/api/documents/{id}"})
        self.assertEqual(spec.get("statusLabels", {}).get("FAILED"), "失败")
        self.assertEqual(spec["fieldSources"]["id"], "#/components/schemas/Document/properties/id")
        self.assertEqual(spec["fieldSources"]["errorMessage"], "#/components/schemas/Document/properties/errorMessage")
        self.assertEqual(spec["operationSources"]["list"], "#/paths/~1api~1documents/get")
        self.assertEqual(spec["filters"][0]["sourcePointer"], "#/paths/~1api~1documents/get/parameters/0")
        self.assertEqual(spec["paginationSources"]["page"], "#/paths/~1api~1documents/get/parameters/2")

    def test_builds_comparison_spec_without_changing_contract_bindings(self):
        split_spec = self.make_spec(layout="split")
        table_spec = self.make_spec(layout="table-drawer")

        self.assertEqual(table_spec["layout"], "table-drawer")
        self.assertEqual(table_spec["bindings"], split_spec["bindings"])
        self.assertEqual(table_spec["source"], split_spec["source"])
        self.assertEqual(table_spec.get("api"), split_spec.get("api"))

    def test_rejects_mapping_to_a_field_absent_from_the_contract(self):
        invalid_mapping = {**MAPPING, "fields": {**MAPPING["fields"], "name": "displayTitle"}}

        with self.assertRaises(PageSpecError) as raised:
            self.make_spec(mapping=invalid_mapping)

        self.assertEqual(raised.exception.path, "#/mapping/fields/name")

    def test_rejects_filter_parameters_that_are_not_declared_by_list_operation(self):
        invalid_mapping = {
            **MAPPING,
            "filters": [{**MAPPING["filters"][0], "parameter": "unknown"}],
        }

        with self.assertRaises(PageSpecError) as raised:
            self.make_spec(mapping=invalid_mapping)

        self.assertEqual(raised.exception.path, "#/mapping/filters/0/parameter")


if __name__ == "__main__":
    unittest.main()
