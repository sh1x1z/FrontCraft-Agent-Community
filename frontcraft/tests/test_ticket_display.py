import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_manifest import digest, manifest
from generator.migration_drill import ticket_project_files, ticket_project_hash, write_archive


class TicketDisplayBaselineTests(unittest.TestCase):
    def test_frozen_copy_request_and_delivery_contents_do_not_change(self):
        self.assertEqual(digest(manifest()),
                         "a0d21b4005a099fbf36b97db8b26ceaa785fd24785cad5dd0480aef9be603fa6")
        samples = (
            ({"title": "冬季值守", "reasonLabel": "值守笔记"},
             "24f677587721ca4e0d39f83a6fdb926feed3e6ad4ae8bebf981eded409655beb"),
            ({"title": "文档服务工单", "description": "仅查看工单", "reasonLabel": "处置说明"},
             "ff440563d86809c9e8ad15e1fb0b39153595d02754ca68700ce85c73c870397f"),
        )
        for copy, project_hash in samples:
            with self.subTest(copy=copy), TemporaryDirectory() as directory:
                spec = ticket_spec()
                spec["page"].update(copy)
                files = ticket_project_files(spec)
                self.assertEqual(ticket_project_hash(files), project_hash)
                archive = Path(directory) / "ticket.zip"
                write_archive(archive, files)
                with ZipFile(archive) as bundle:
                    self.assertEqual(bundle.namelist(), sorted(files))
                    self.assertEqual(
                        {name: bundle.read(name) for name in bundle.namelist()},
                        {name: content.encode("utf-8") for name, content in files.items()},
                    )
                second_archive = Path(directory) / "ticket-second.zip"
                write_archive(second_archive, files)
                self.assertEqual(archive.read_bytes(), second_archive.read_bytes())


class TicketDisplayProtocolTests(unittest.TestCase):
    def test_enum_paths_accept_only_literal_values(self):
        from engine.ticket_presentation import normalize_ticket_patch

        compact = {"path": "/presentation/listDensity", "value": "compact"}
        prominent = {"path": "/presentation/reasonEmphasis", "value": "prominent"}
        self.assertEqual(normalize_ticket_patch([prominent, compact]),
                         {"listDensity": "compact", "reasonEmphasis": "prominent"})
        for patch in (
            [compact, compact], [{**compact, "value": " compact"}], [{**compact, "value": []}],
            [{**compact, "value": "display:none"}], [{**compact, "value": "prominent"}],
            [{**prominent, "value": False}], [{**prominent, "path": "/presentation/css"}],
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                normalize_ticket_patch(patch)


    def test_optional_display_settings_do_not_change_the_trusted_structure(self):
        from engine.natural_language_spec import apply_ticket_patch, validate_ticket_page_spec

        base = ticket_spec()
        patch = [{"path": "/presentation/listDensity", "value": "compact"}]
        changed = apply_ticket_patch(base, patch)
        self.assertEqual(changed, {**base, "presentation": {"listDensity": "compact"}})
        self.assertNotIn("presentation", base)
        self.assertTrue(validate_ticket_page_spec(changed))
        self.assertEqual(apply_ticket_patch(changed, [{**patch[0], "value": "standard"}]), base)
        for forged in (
            {**changed, "layout": "table-drawer"}, {**changed, "pageId": "outside"},
            {**changed, "presentation": {"reasonEmphasis": False}},
            {**changed, "presentation": {"listDensity": "standard"}},
            {**changed, "presentation": {}},
            {**changed, "presentation": {"theme": "custom"}},
        ):
            with self.subTest(forged=forged):
                self.assertFalse(validate_ticket_page_spec(forged))


    def test_offline_single_settings_and_restore_defaults(self):
        from engine.natural_language_spec import OfflineTicketAdapter, ticket_proposal_for_spec

        base = ticket_spec()
        for instruction, expected in (
            ("列表改为紧凑", {"listDensity": "compact"}),
            ("突出处理记录", {"listDensity": "compact", "reasonEmphasis": "prominent"}),
            ("列表改为标准", {"reasonEmphasis": "prominent"}),
            ("处理记录恢复普通", None),
        ):
            with self.subTest(instruction=instruction):
                result = ticket_proposal_for_spec(instruction, base, OfflineTicketAdapter(base))
                self.assertEqual(result.status, "ready")
                self.assertEqual(result.spec.get("presentation"), expected)
                self.assertEqual(result.spec["page"], base["page"])
                base = result.spec
        self.assertEqual(base, ticket_spec())


    def test_both_local_modes_handle_combination_and_refuse_unknown_clauses(self):
        from engine.natural_language_spec import OfflineTicketAdapter, ticket_proposal_for_spec
        from engine.responses_adapter import ResponsesAdapter
        from engine.ticket_model import ticket_model_response

        for requirement, status in (
            ("列表改为紧凑，突出处理记录", "ready"),
            ("列表改为紧凑；标题改为「上午，值班」", "ready"),
            ("列表改为紧凑，改用生产接口", "rejected"),
            ("列表改为紧凑；列表改为标准", "clarification_required"),
            ("调整列表密度", "clarification_required"),
            ("标题改为「列表改为紧凑」", "ready"),
        ):
            with self.subTest(requirement=requirement):
                base = ticket_spec()
                direct = ticket_proposal_for_spec(requirement, base, OfflineTicketAdapter(base))
                simulated = ticket_proposal_for_spec(requirement, base, ResponsesAdapter("offline", ticket_model_response))
                self.assertEqual(direct.status, status)
                self.assertEqual(direct, simulated)
                if requirement == "列表改为紧凑，突出处理记录":
                    self.assertEqual(direct.spec, {**base, "presentation": {
                        "listDensity": "compact", "reasonEmphasis": "prominent",
                    }})
                if requirement.startswith("标题改为"):
                    self.assertNotIn("presentation", direct.spec)


    def test_diff_shows_only_changed_values_with_user_facing_labels(self):
        from engine.natural_language_spec import apply_ticket_patch, ticket_copy_changes

        base = ticket_spec()
        updated = apply_ticket_patch(base, [
            {"path": "/presentation/listDensity", "value": "compact"},
            {"path": "/presentation/reasonEmphasis", "value": "prominent"},
        ])
        self.assertEqual(ticket_copy_changes(base, updated), [
            {"field": "listDensity", "label": "列表密度", "before": "标准", "after": "紧凑"},
            {"field": "reasonEmphasis", "label": "处理记录", "before": "普通", "after": "突出"},
        ])
        self.assertEqual(ticket_copy_changes(updated, base), [
            {"field": "listDensity", "label": "列表密度", "before": "紧凑", "after": "标准"},
            {"field": "reasonEmphasis", "label": "处理记录", "before": "突出", "after": "普通"},
        ])


    def test_standalone_generator_applies_each_setting_without_changing_fixtures(self):
        compact = {**ticket_spec(), "presentation": {"listDensity": "compact"}}
        prominent = {**ticket_spec(), "presentation": {"reasonEmphasis": "prominent"}}
        original = ticket_project_files(ticket_spec())
        compact_files = ticket_project_files(compact)
        prominent_files = ticket_project_files(prominent)
        self.assertIn('document-list ticket-density-compact', compact_files["src/App.vue"])
        self.assertIn('min-height: 44px', compact_files["src/App.vue"])
        self.assertNotIn('ticket-reason-prominent', compact_files["src/App.vue"])
        self.assertIn('failure-reason ticket-reason-prominent', prominent_files["src/App.vue"])
        self.assertNotIn('ticket-density-compact', prominent_files["src/App.vue"])
        for path in ("tickets.json", "vite.config.ts", "package-lock.json"):
            self.assertEqual((compact_files[path], prominent_files[path]), (original[path], original[path]))
