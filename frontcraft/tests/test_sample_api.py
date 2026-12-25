import json
import urllib.error
import urllib.parse
import urllib.request
import unittest

from generator.samples import sample_documents
from runner.sample_api import SampleDocumentApi


class SampleDocumentApiTests(unittest.TestCase):
    def setUp(self):
        self.api = SampleDocumentApi()
        self.api.start()
        self.addCleanup(self.api.close)

    def get_json(self, path):
        with urllib.request.urlopen(self.api.origin + path, timeout=3) as response:
            return response.status, json.loads(response.read())

    def test_list_matches_fixed_document_contract(self):
        status, payload = self.get_json("/api/documents?page=1&size=10")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 23)
        self.assertEqual((payload["page"], payload["size"]), (1, 10))
        self.assertEqual(payload["items"], sample_documents()[:10])
        self.assertEqual(set(payload), {"items", "total", "page", "size"})

    def test_filter_and_pagination_match_page_contract(self):
        status, filtered = self.get_json("/api/documents?name=%E6%8E%A5%E5%85%A5&status=FAILED")
        self.assertEqual(status, 200)
        self.assertEqual([item["name"] for item in filtered["items"]], ["接入规范.pdf", "设备接入规范.pdf"])
        self.assertEqual(filtered["total"], 2)
        _, second = self.get_json("/api/documents?page=2&size=10")
        _, last = self.get_json("/api/documents?page=3&size=10")
        self.assertEqual((len(second["items"]), second["page"]), (10, 2))
        self.assertEqual((len(last["items"]), last["page"]), (3, 3))

    def test_detail_lookup_and_unknown_id(self):
        status, detail = self.get_json("/api/documents/doc-017")
        self.assertEqual(status, 200)
        self.assertEqual(detail, next(item for item in sample_documents() if item["id"] == "doc-017"))
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.get_json("/api/documents/missing")
        self.assertEqual(error.exception.code, 404)
        self.assertEqual(json.loads(error.exception.read())["message"], "Document not found")
        error.exception.close()

    def test_rejects_invalid_queries_paths_and_methods(self):
        for path in ("/api/documents?page=0", "/api/documents?unknown=x", "/outside"):
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as error:
                self.get_json(path)
            self.assertEqual(error.exception.code, 400 if "?" in path else 404)
            error.exception.close()
        request = urllib.request.Request(self.api.origin + "/api/documents", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(error.exception.code, 405)
        error.exception.close()

    def test_filtered_page_beyond_last_keeps_match_total(self):
        query = urllib.parse.urlencode({"name": "接入", "status": "FAILED", "size": 1})
        endpoint = f"/api/documents?{query}"
        status, last = self.get_json(endpoint + "&page=2")
        self.assertEqual((status, last["total"], last["page"], last["size"]), (200, 2, 2, 1))
        self.assertEqual([item["id"] for item in last["items"]], ["doc-001"])
        status, beyond = self.get_json(endpoint + "&page=3")
        self.assertEqual(status, 200)
        self.assertEqual(beyond, {"items": [], "total": 2, "page": 3, "size": 1})

    def test_rejects_duplicate_status_then_accepts_single_filter(self):
        endpoint = "/api/documents?status=FAILED"
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get_json(endpoint + "&status=READY")
        with caught.exception as response:
            self.assertEqual(response.code, 400)
            self.assertEqual(json.loads(response.read()), {"message": "Invalid request"})
        status, filtered = self.get_json(endpoint + "&size=2")
        self.assertEqual((status, filtered["total"]), (200, 12))
        self.assertEqual([item["status"] for item in filtered["items"]], ["FAILED", "FAILED"])

    def test_failed_document_preserves_explicit_null_reason_in_list_and_detail(self):
        query = urllib.parse.urlencode({"name": "用户反馈汇总", "status": "FAILED"})
        status, listing = self.get_json(f"/api/documents?{query}")
        self.assertEqual((status, listing["total"]), (200, 1))
        item, = listing["items"]
        self.assertEqual((item["id"], item["status"]), ("doc-022", "FAILED"))
        self.assertIsNone(item["errorMessage"])
        status, detail = self.get_json("/api/documents/doc-022")
        self.assertEqual(status, 200)
        self.assertEqual(detail, item)

    def test_list_accepts_maximum_page_size_and_rejects_next_integer(self):
        status, listing = self.get_json("/api/documents?page=1&size=100")
        self.assertEqual((status, listing["size"], listing["total"], len(listing["items"])), (200, 100, 23, 23))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get_json("/api/documents?page=1&size=101")
        with caught.exception as response:
            self.assertEqual(response.code, 400)
            self.assertEqual(json.loads(response.read()), {"message": "Invalid request"})

    def test_name_query_matches_case_insensitively_without_changing_original_names(self):
        query = urllib.parse.urlencode({"name": "接入规范.PDF"})
        status, listing = self.get_json(f"/api/documents?{query}")
        self.assertEqual((status, listing["total"]), (200, 2))
        self.assertEqual([(item["id"], item["name"]) for item in listing["items"]],
                         [("doc-017", "接入规范.pdf"), ("doc-001", "设备接入规范.pdf")])

    def test_equal_timestamps_keep_stable_order_across_page_boundary(self):
        endpoint = "/api/documents?status=FAILED&size=2"
        status, first = self.get_json(endpoint + "&page=1")
        self.assertEqual((status, first["total"]), (200, 12))
        status, second = self.get_json(endpoint + "&page=2")
        self.assertEqual((status, second["total"]), (200, 12))
        self.assertEqual([item["id"] for item in first["items"]], ["doc-017", "doc-016"])
        self.assertEqual([item["id"] for item in second["items"]], ["doc-018", "doc-014"])
        self.assertEqual(first["items"][-1]["updatedAt"], second["items"][0]["updatedAt"])
        self.assertEqual(self.get_json(endpoint + "&page=1"), (200, first))

    def test_records_real_http_request_without_client_headers(self):
        self.get_json("/api/documents?status=FAILED&page=2&size=10")
        requests = self.api.requests
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0], {
            "method": "GET", "path": "/api/documents",
            "query": {"status": "FAILED", "page": "2", "size": "10"}, "status": 200,
        })
        self.assertNotIn("headers", requests[0])

    def test_server_binds_loopback_and_closes_cleanly(self):
        self.assertEqual(urllib.parse.urlsplit(self.api.origin).hostname, "127.0.0.1")
        self.api.close()
        self.api.start()
        self.assertEqual(self.get_json("/api/documents?size=1")[0], 200)


if __name__ == "__main__":
    unittest.main()
