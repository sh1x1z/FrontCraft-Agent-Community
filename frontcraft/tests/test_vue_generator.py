import unittest

try:
    from engine.contracts import parse_openapi_contract
    from engine.page_spec import build_page_spec
except ImportError:
    parse_openapi_contract = None
    build_page_spec = None

try:
    from generator.vue_generator import GenerationError, render_vue_page
    from generator.vue_project import render_vue_project_files
except ImportError:
    GenerationError = RuntimeError
    render_vue_page = None
    render_vue_project_files = None

from test_contracts import OPENAPI_DOCUMENT
from test_page_spec import MAPPING


class RenderVuePageTests(unittest.TestCase):
    def make_spec(self, layout="split"):
        self.assertTrue(callable(parse_openapi_contract), "OpenAPI parser is not implemented")
        self.assertTrue(callable(build_page_spec), "PageSpec builder is not implemented")
        return build_page_spec(parse_openapi_contract(OPENAPI_DOCUMENT), MAPPING, layout=layout)

    def render(self, spec):
        self.assertTrue(callable(render_vue_page), "Vue page generator is not implemented")
        return render_vue_page(spec)

    def test_generates_split_page_with_declared_api_bindings_and_failure_states(self):
        source = self.render(self.make_spec())

        self.assertIn('<script setup lang="ts">', source)
        self.assertIn('class="document-page layout-split"', source)
        self.assertIn('"listPath":"/api/documents"', source)
        self.assertIn('"detailPath":"/api/documents/{id}"', source)
        self.assertIn('"FAILED":"失败"', source)
        self.assertIn("async function loadDocuments", source)
        self.assertIn("async function selectDocument", source)
        self.assertIn("加载失败", source)
        self.assertIn("暂无失败详情", source)
        self.assertIn("重试详情", source)

    def test_generates_table_layout_using_the_same_field_bindings(self):
        source = self.render(self.make_spec(layout="table-drawer"))

        self.assertIn('class="document-page layout-table-drawer"', source)
        self.assertIn("<table", source)
        self.assertIn('"name":"name"', source)
        self.assertIn('"status":"status"', source)

    def test_exports_a_standalone_vue_project_with_pinned_dependencies(self):
        files = render_vue_project_files(self.make_spec())

        self.assertIn("src/App.vue", files)
        self.assertIn("src/main.ts", files)
        self.assertIn('"build": "npm run typecheck && vite build"', files["package.json"])
        self.assertIn('"vue": "3.5.47"', files["package.json"])
        self.assertIn("@vitejs/plugin-vue", files["package.json"])

    def test_renders_legacy_spec_without_page_using_default_presentation(self):
        spec = self.make_spec()
        legacy_spec = {key: value for key, value in spec.items() if key != "page"}

        source = self.render(legacy_spec)
        files = render_vue_project_files(legacy_spec)

        self.assertIn('"title":"文档管理"', source)
        self.assertIn('"description":"按名称和状态筛选，查看文档解析结果。"', source)
        self.assertIn('<title>文档管理</title>', files["index.html"])
        self.assertNotIn("page", legacy_spec)

    def test_standalone_html_title_escapes_markup_delimiters(self):
        spec = self.make_spec()
        title = "</title><script>globalThis.__fcTitleProbe=1</script>"
        spec["page"]["title"] = title

        files = render_vue_project_files(spec)

        self.assertIn(
            "<title>&lt;/title&gt;&lt;script&gt;globalThis.__fcTitleProbe=1&lt;/script&gt;</title>",
            files["index.html"],
        )
        self.assertNotIn("<title></title><script>", files["index.html"])

    def test_failure_emphasis_is_an_optional_boolean_and_requires_a_reason(self):
        spec = self.make_spec()
        self.assertNotIn(".failure-reason.emphasized", self.render(spec))
        spec["detail"]["emphasizeFailure"] = True
        source = self.render(spec)
        self.assertIn(".failure-reason.emphasized", source)
        self.assertIn("emphasized: Boolean(valueAt(selectedDocument, pageSpec.bindings.errorMessage))", source)
        spec["detail"]["emphasizeFailure"] = "false"
        with self.assertRaises(GenerationError) as raised:
            self.render(spec)
        self.assertEqual(raised.exception.path, "#/detail/emphasizeFailure")

    def test_rejects_unknown_page_spec_versions(self):
        invalid_spec = {**self.make_spec(), "schemaVersion": 2}

        with self.assertRaises(GenerationError) as raised:
            self.render(invalid_spec)

        self.assertEqual(raised.exception.path, "#/schemaVersion")


if __name__ == "__main__":
    unittest.main()
