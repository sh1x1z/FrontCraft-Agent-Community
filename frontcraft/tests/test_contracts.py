import json
import unittest
from pathlib import Path

try:
    from engine.contracts import ContractError, parse_openapi_contract
except ImportError:
    ContractError = RuntimeError
    parse_openapi_contract = None


OPENAPI_DOCUMENT = json.loads((Path(__file__).parents[1] / "examples" / "documents" / "documents.openapi.json").read_text(encoding="utf-8"))


class ParseOpenApiContractTests(unittest.TestCase):
    def parse_document(self, document):
        self.assertTrue(callable(parse_openapi_contract), "parse_openapi_contract is not implemented")
        return parse_openapi_contract(document)

    def test_extracts_list_and_detail_operations_with_query_and_path_parameters(self):
        contract = self.parse_document(OPENAPI_DOCUMENT)

        self.assertEqual(contract["version"], "3.0.3")
        self.assertEqual(set(contract["operations"]), {"listDocuments", "getDocument"})
        listing = contract["operations"]["listDocuments"]
        detail = contract["operations"]["getDocument"]
        self.assertEqual((listing["method"], listing["path"]), ("GET", "/api/documents"))
        self.assertEqual({(p["name"], p["in"]) for p in listing["parameters"]}, {
            ("name", "query"), ("status", "query"), ("page", "query"), ("size", "query")
        })
        self.assertEqual(detail["parameters"][0]["name"], "id")
        self.assertEqual(detail["parameters"][0]["in"], "path")
        self.assertTrue(detail["parameters"][0]["required"])

    def test_resolves_local_schema_references_and_preserves_enums_and_nullable_fields(self):
        contract = self.parse_document(OPENAPI_DOCUMENT)

        page_schema = contract["operations"]["listDocuments"]["response_schema"]
        document_schema = page_schema["properties"]["items"]["items"]
        self.assertEqual(document_schema["properties"]["status"]["enum"], ["PENDING", "PROCESSING", "READY", "FAILED"])
        self.assertTrue(document_schema["properties"]["errorMessage"]["nullable"])
        self.assertEqual(page_schema["properties"]["total"]["type"], "integer")

    def test_rejects_openapi_versions_outside_supported_3_0_range_with_source_path(self):
        unsupported_document = {**OPENAPI_DOCUMENT, "openapi": "3.1.0"}

        with self.assertRaises(ContractError) as raised:
            self.parse_document(unsupported_document)

        self.assertEqual(raised.exception.path, "#/openapi")

    def test_rejects_external_schema_references_with_source_path(self):
        document_with_external_reference = {
            **OPENAPI_DOCUMENT,
            "paths": {
                **OPENAPI_DOCUMENT["paths"],
                "/api/documents": {
                    "get": {
                        **OPENAPI_DOCUMENT["paths"]["/api/documents"]["get"],
                        "responses": {
                            "200": {
                                "content": {
                                    "application/json": {
                                        "schema": {"$ref": "https://example.invalid/Document.json"}
                                    }
                                }
                            }
                        },
                    }
                },
            },
        }

        with self.assertRaises(ContractError) as raised:
            self.parse_document(document_with_external_reference)

        self.assertIn("#/paths/", raised.exception.path)


if __name__ == "__main__":
    unittest.main()
