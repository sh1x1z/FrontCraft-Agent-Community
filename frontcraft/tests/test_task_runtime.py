import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import Mock, patch

from engine.design_agent import FixedAdapter, ToolCall
from engine.responses_adapter import ResponsesAdapter
from engine.task_runtime import RuntimeConflict, TaskRuntime
from engine.trusted_ticket import ticket_spec
from generator.migration_drill import ticket_project_files, ticket_project_hash

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = json.loads((ROOT / "examples/documents/documents.openapi.json").read_text(encoding="utf-8"))
MAPPING = json.loads((ROOT / "examples/documents/page-mapping.json").read_text(encoding="utf-8"))


class TaskRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "runtime.sqlite3"
        self.runtime = TaskRuntime(self.db_path)
        self.addCleanup(self.close_runtime)
        self.project = self.runtime.create_project("文档管理")
        self.contract = self.runtime.import_contract(self.project["id"], DOCUMENT, MAPPING)

    def close_runtime(self):
        if getattr(self, "runtime", None) is not None:
            self.runtime.close()
            self.runtime = None

    def start_run(self, request_key="request-1"):
        return self.runtime.start_run(
            self.project["id"], self.contract["id"], "生成文档管理页面，优先使用 B 分栏", request_key
        )

    def test_page_spec_check_runs_build_before_browser_and_binds_evidence_to_version(self):
        build = Mock()
        browser = Mock()
        self.runtime.close()
        self.runtime = TaskRuntime(self.db_path, build_runner=build, page_spec_browser_runner=browser)
        project = self.runtime.create_project("自然语言工单")
        spec = ticket_spec()
        spec["page"]["title"] = "值班工单"
        project_hash = ticket_project_hash(ticket_project_files(spec))
        build.build_ticket.return_value = {"result": "passed", "projectHash": project_hash, "summary": "build passed"}
        browser.return_value = {"result": "passed", "projectHash": project_hash, "summary": "browser passed"}
        version = self.runtime.save_page_spec_version(project["id"], "工单值班视图", spec)

        report = self.runtime.check_page_spec(version["id"])

        build.build_ticket.assert_called_once_with(spec)
        browser.assert_called_once_with(spec, build_project_hash=project_hash)
        self.assertEqual(report["result"], "passed")
        self.assertEqual(report["versionId"], version["id"])
        self.assertEqual(report["sourceHash"], self.runtime.page_spec_version(project["id"], version["id"])["sourceHash"])
        self.assertEqual(report["deliveryEvidence"]["overall"], "not_run")
        self.assertEqual(len(report["deliveryEvidence"]["evidenceHash"]), 64)
        self.assertEqual(self.runtime.page_spec_check(report["id"]), report)
        self.assertEqual(self.runtime.page_spec_check_history(version["id"]), [report])

    def test_page_spec_check_blocks_missing_or_mismatched_project_evidence(self):
        from hashlib import sha256

        spec = ticket_spec()
        expected = sha256(json.dumps(ticket_project_files(spec), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        version = self.runtime.save_page_spec_version(self.project["id"], "工单视图", spec)
        build = self.runtime._build_runner = Mock()
        browser = self.runtime._page_spec_browser_runner = Mock()
        for build_hash, browser_hash in [(None, None), ("wrong", "wrong"), (expected, None), (expected, "wrong")]:
            with self.subTest(build=build_hash, browser=browser_hash):
                build.build_ticket.return_value = {"result": "passed", "projectHash": build_hash}
                browser.reset_mock()
                browser.return_value = {"result": "passed", "projectHash": browser_hash}
                report = self.runtime.check_page_spec(version["id"])
                self.assertEqual(report["result"], "blocked")
                self.assertEqual(report["stage"], "build" if build_hash != expected else "browser")
                self.assertEqual(browser.call_count, int(build_hash == expected))

    def test_page_spec_check_never_runs_browser_after_failed_build(self):
        build = Mock()
        build.build_ticket.return_value = {"result": "failed", "stage": "typecheck", "summary": "typecheck failed"}
        browser = Mock()
        self.runtime.close()
        self.runtime = TaskRuntime(self.db_path, build_runner=build, page_spec_browser_runner=browser)
        project = self.runtime.create_project("自然语言工单")
        version = self.runtime.save_page_spec_version(project["id"], "工单值班视图", ticket_spec())

        report = self.runtime.check_page_spec(version["id"])

        self.assertEqual(report["result"], "failed")
        self.assertEqual(report["stage"], "build")
        browser.assert_not_called()
        self.assertEqual(self.runtime.page_spec_check(report["id"])["result"], "failed")

    def test_page_spec_revision_only_changes_allowlisted_presentation_and_links_parent(self):
        build = Mock()
        build.build_ticket.return_value = {"result": "passed", "projectHash": ticket_project_hash(ticket_project_files(ticket_spec()))}
        browser = Mock(return_value={"result": "failed", "stage": "browser"})
        self.runtime.close()
        self.runtime = TaskRuntime(self.db_path, build_runner=build, page_spec_browser_runner=browser)
        project = self.runtime.create_project("自然语言工单")
        base = self.runtime.save_page_spec_version(project["id"], "工单视图", ticket_spec())
        with self.assertRaises(RuntimeConflict):
            self.runtime.revise_page_spec_version(project["id"], base["id"], {"title": "不应在门禁前修改"})
        self.runtime.check_page_spec(base["id"])

        revised = self.runtime.revise_page_spec_version(
            project["id"], base["id"], {"title": "值班工单", "reasonLabel": "处理结论"}
        )

        self.assertEqual(revised["parentId"], base["id"])
        self.assertEqual(revised["spec"]["page"]["title"], "值班工单")
        self.assertEqual(revised["spec"]["page"]["reasonLabel"], "处理结论")
        self.assertEqual(revised["spec"]["api"], base["spec"]["api"])
        with self.assertRaises(ValueError):
            self.runtime.revise_page_spec_version(project["id"], base["id"], {"api": {"listPath": "/write"}})

    def test_page_spec_browser_failure_is_persisted_and_never_passes(self):
        build = Mock()
        build.build_ticket.return_value = {"result": "passed", "projectHash": ticket_project_hash(ticket_project_files(ticket_spec()))}
        browser = Mock(return_value={"result": "failed", "stage": "browser", "summary": "assertion failed"})
        self.runtime.close()
        self.runtime = TaskRuntime(self.db_path, build_runner=build, page_spec_browser_runner=browser)
        project = self.runtime.create_project("自然语言工单")
        version = self.runtime.save_page_spec_version(project["id"], "工单视图", ticket_spec())

        report = self.runtime.check_page_spec(version["id"])

        self.assertEqual((report["result"], report["stage"]), ("failed", "browser"))
        self.assertEqual(self.runtime.page_spec_check(report["id"]), report)

    def test_page_spec_browser_runner_exception_is_recorded_as_blocked(self):
        build = Mock()
        build.build_ticket.return_value = {"result": "passed", "projectHash": ticket_project_hash(ticket_project_files(ticket_spec()))}
        browser = Mock(side_effect=RuntimeError("sensitive local diagnostic"))
        self.runtime.close()
        self.runtime = TaskRuntime(self.db_path, build_runner=build, page_spec_browser_runner=browser)
        project = self.runtime.create_project("自然语言工单")
        version = self.runtime.save_page_spec_version(project["id"], "工单视图", ticket_spec())

        report = self.runtime.check_page_spec(version["id"])

        self.assertEqual((report["result"], report["stage"]), ("blocked", "browser"))
        self.assertNotIn("sensitive local diagnostic", json.dumps(report, ensure_ascii=False))
        self.assertEqual(self.runtime.page_spec_check(report["id"]), report)

    def test_start_run_is_idempotent_and_waits_for_layout_decision(self):
        first = self.start_run()
        second = self.start_run()

        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["status"], "waiting_decision")
        self.assertEqual(first["mode"], "fixed")
        self.assertEqual(first["pendingDecision"]["kind"], "select_layout")
        self.assertEqual(first["pendingDecision"]["version"], 1)
        self.assertEqual({item["layout"] for item in first["candidates"]}, {"split", "table-drawer"})
        self.assertEqual(len(self.runtime.events(first["id"])), 3)

    def test_snapshot_and_events_survive_reopen(self):
        run = self.start_run()
        before = self.runtime.snapshot(run["id"])
        before_events = self.runtime.events(run["id"])
        self.runtime.close()
        self.runtime = TaskRuntime(self.db_path)

        self.assertEqual(self.runtime.snapshot(run["id"]), before)
        self.assertEqual(self.runtime.events(run["id"]), before_events)
        self.assertEqual([event["seq"] for event in self.runtime.events(run["id"], after=1)], [2, 3])

    def test_stale_decision_is_rejected_without_new_event(self):
        run = self.start_run()
        before = self.runtime.snapshot(run["id"])
        event_count = len(self.runtime.events(run["id"]))

        with self.assertRaises(RuntimeConflict):
            self.runtime.submit_decision(run["id"], "layout-choice", version=0, choice="B")

        with self.assertRaises(RuntimeConflict):
            self.runtime.submit_decision(run["id"], "wrong-choice", version=1, choice="B")

        self.assertEqual(self.runtime.snapshot(run["id"]), before)
        self.assertEqual(len(self.runtime.events(run["id"])), event_count)

    def test_selecting_layout_activates_selected_revision(self):
        run = self.start_run()
        completed = self.runtime.submit_decision(run["id"], "layout-choice", version=1, choice="B")
        snapshot = self.runtime.snapshot(run["id"])

        self.assertEqual(completed["status"], "succeeded")
        self.assertEqual(snapshot["status"], "succeeded")
        self.assertEqual(snapshot["activeRevision"]["layout"], "split")
        self.assertEqual(snapshot["activeRevision"]["mode"], "fixed")
        self.assertIsNone(snapshot["pendingDecision"])
        self.assertEqual({item["layout"] for item in snapshot["candidates"]}, {"split", "table-drawer"})
        self.assertEqual([event["kind"] for event in self.runtime.events(run["id"])], [
            "run.created", "candidates.ready", "decision.waiting", "decision.accepted", "run.completed"
        ])

    def test_fixed_runs_never_report_unexecuted_checks_as_passed(self):
        run = self.start_run()
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        edited = self.runtime.revise(run["id"], selected["activeRevision"]["id"], "突出失败原因", False)
        restored = self.runtime.revise(run["id"], edited["activeRevision"]["id"], None, True)
        for snapshot in (run, selected, edited, restored):
            self.assertEqual(snapshot.get("execution"), {
                "modelCalls": 0, "checks": {"build": "not_run", "browser": "not_run"},
            })

    def test_build_checks_only_current_revision_and_preserves_evidence_after_reopen(self):
        run = self.start_run()
        candidate = run['candidates'][0]['id']
        with self.assertRaises(RuntimeConflict):
            self.runtime.check_build(candidate)
        base = self.runtime.submit_decision(run['id'], 'layout-choice', 1, 'B')['activeRevision']
        blocked = self.runtime.check_build(base['id'])
        self.assertEqual((blocked['result'], blocked['stage']), ('blocked', 'disabled'))
        self.close_runtime()
        runner = Mock(side_effect=[
            {'result': 'failed', 'stage': 'typecheck', 'summary': '类型检查失败', 'exitCode': 21},
            {'result': 'passed', 'stage': 'build', 'summary': '构建通过', 'outputHash': 'a' * 64},
        ])
        self.runtime = TaskRuntime(self.db_path, build_runner=runner)
        failed = self.runtime.check_build(base['id'])
        self.assertEqual(self.runtime.snapshot(run['id'])['execution']['checks']['build'], 'failed')
        passed = self.runtime.check_build(base['id'])
        self.assertEqual(passed['sourceHash'], base['sourceHash'])
        self.assertEqual(self.runtime.snapshot(run['id'])['execution'], {
            'modelCalls': 0, 'checks': {'build': 'passed', 'browser': 'not_run'},
        })
        edited = self.runtime.revise(run['id'], base['id'], '突出失败原因', False)
        with self.assertRaises(RuntimeConflict):
            self.runtime.check_build(base['id'])
        restored = self.runtime.revise(run['id'], edited['activeRevision']['id'], None, True)
        for snapshot in [edited, restored]:
            self.assertEqual(snapshot['execution']['checks']['build'], 'not_run')
        self.assertEqual(runner.call_count, 2)
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        checks = self.runtime.build_history(base['id'])
        self.assertEqual(checks, [blocked, failed, passed])
        events = self.runtime.events(run['id'], 5)[:3]
        for event, record in zip(events, checks, strict=True):
            self.assertEqual(event['kind'], 'check.' + record['result'])
            self.assertEqual(event['payload']['revisionId'], base['id'])
            self.assertEqual(self.runtime.build_check(event['payload']['checkId']), record)

    def test_build_rejects_switched_project_and_real_or_review_runs(self):
        first = self.start_run()
        base = self.runtime.submit_decision(first['id'], 'layout-choice', 1, 'A')['activeRevision']
        other = self.start_run('second')
        current = self.runtime.submit_decision(other['id'], 'layout-choice', 1, 'B')['activeRevision']
        with self.assertRaises(RuntimeConflict):
            self.runtime.check_build(base['id'])
        for mode in ['review', 'live', 'simulated']:
            with self.runtime.connection:
                self.runtime.connection.execute('UPDATE runs SET mode = ? WHERE id = ?', (mode, other['id']))
            with self.assertRaises(RuntimeConflict):
                self.runtime.check_build(current['id'])
        self.assertEqual(self.runtime.build_history(current['id']), [])

    def test_slow_build_allows_reads_and_edits_without_crossing_versions(self):
        entered, resume = Event(), Event()

        def slow_build(spec):
            entered.set()
            if not resume.wait(3):
                raise TimeoutError('runtime locked during build')
            return {'result': 'failed', 'stage': 'build', 'summary': '构建失败', 'exitCode': 22}

        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path, build_runner=slow_build)
        run = self.start_run()
        base = self.runtime.submit_decision(run['id'], 'layout-choice', 1, 'B')['activeRevision']
        thread = Thread(target=self.runtime.check_build, args=(base['id'],))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaises(RuntimeConflict):
                self.runtime.check_build(base['id'])
            self.runtime.revise(run['id'], base['id'], '突出失败原因', False)
        finally:
            resume.set()
            thread.join(4)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.runtime.build_history(base['id'])[0]['result'], 'failed')
        self.assertEqual(self.runtime.snapshot(run['id'])['execution']['checks']['build'], 'not_run')

    def test_browser_requires_latest_passed_build_and_current_fixed_revision(self):
        self.close_runtime()
        browser = Mock(return_value={"result": "passed", "summary": "浏览器检查通过"})
        build = Mock(return_value={"result": "passed", "summary": "构建通过", "projectHash": "a" * 64})
        self.runtime = TaskRuntime(self.db_path, build_runner=build, browser_runner=browser)
        run = self.start_run()
        with self.assertRaises(RuntimeConflict):
            self.runtime.check_browser(run["candidates"][0]["id"])
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        revision = selected["activeRevision"]["id"]
        with self.assertRaisesRegex(RuntimeConflict, "构建"):
            self.runtime.check_browser(revision)
        self.assertEqual(self.runtime.snapshot(run["id"]), selected)
        passed = self.runtime.check_build(revision)
        report = self.runtime.check_browser(revision)
        self.assertEqual(report["buildCheckId"], passed["id"])
        browser.assert_called_once_with(selected["activeRevision"]["spec"], build_project_hash="a" * 64)
        for result in ["failed", "blocked"]:
            build.return_value = {"result": result, "summary": "构建未通过"}
            self.runtime.check_build(revision)
            before = self.runtime.events(run["id"])
            with self.assertRaisesRegex(RuntimeConflict, "构建"):
                self.runtime.check_browser(revision)
            self.assertEqual(self.runtime.events(run["id"]), before)
        build.return_value = {"result": "passed", "summary": "构建通过"}
        self.runtime.check_build(revision)
        for mode in ["live", "review", "simulated"]:
            with self.runtime.connection:
                self.runtime.connection.execute("UPDATE runs SET mode = ? WHERE id = ?", (mode, run["id"]))
            with self.assertRaisesRegex(RuntimeConflict, "固定响应"):
                self.runtime.check_browser(revision)
        other = self.start_run("switch-project-revision")
        self.runtime.submit_decision(other["id"], "layout-choice", 1, "A")
        with self.assertRaisesRegex(RuntimeConflict, "当前选中"):
            self.runtime.check_browser(revision)
        self.assertEqual(self.runtime.browser_history(revision), [report])
        self.assertEqual(browser.call_count, 1)

    def test_browser_reports_remain_bound_to_original_revision_after_edit_and_reopen(self):
        self.close_runtime()
        references = [{"kind": "screenshot", "path": "evidence-id/390.png", "sha256": "b" * 64}]
        browser = Mock(side_effect=[{"result": "failed", "summary": "断言失败"},
                                    {"result": "passed", "summary": "通过", "evidence": references}])
        self.runtime = TaskRuntime(self.db_path, build_runner=lambda _: {"result": "passed", "summary": "构建通过"},
                                   browser_runner=browser)
        run = self.start_run()
        base = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")["activeRevision"]["id"]
        self.runtime.check_build(base)
        first, second = self.runtime.check_browser(base), self.runtime.check_browser(base)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.runtime.snapshot(run["id"])["execution"]["checks"]["browser"], "passed")
        edited = self.runtime.revise(run["id"], base, "突出失败原因", False)
        restored = self.runtime.revise(run["id"], edited["activeRevision"]["id"], None, True)
        for snapshot in [edited, restored]:
            self.assertEqual(snapshot["execution"]["checks"], {"build": "not_run", "browser": "not_run"})
            self.assertEqual(self.runtime.browser_history(snapshot["activeRevision"]["id"]), [])
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        self.assertEqual(self.runtime.browser_history(base), [first, second])
        self.assertEqual(self.runtime.browser_check(second["id"])["evidence"], references)
        self.assertEqual(self.runtime.events(run["id"])[-3]["kind"], "browser.passed")
        self.assertEqual(self.runtime.snapshot(run["id"]), restored)

    def test_browser_concurrency_rejects_checks_without_locking_sqlite(self):
        entered, resume = Event(), Event()
        def slow_browser(spec, **kwargs):
            entered.set()
            if not resume.wait(3):
                raise TimeoutError("runtime locked during browser check")
            return {"result": "passed", "summary": "浏览器检查通过"}

        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path, build_runner=lambda _: {"result": "passed", "summary": "构建通过"},
                                   browser_runner=slow_browser)
        run = self.start_run()
        base = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")["activeRevision"]["id"]
        self.runtime.check_build(base)
        thread = Thread(target=self.runtime.check_browser, args=(base,))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            for check in [self.runtime.check_build, self.runtime.check_browser]:
                with self.assertRaisesRegex(RuntimeConflict, "正在运行"):
                    check(base)
            edited = self.runtime.revise(run["id"], base, "突出失败原因", False)
            self.assertEqual(edited["execution"]["checks"]["browser"], "not_run")
        finally:
            resume.set()
            thread.join(4)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.runtime.browser_history(base)[0]["result"], "passed")
        self.assertEqual(self.runtime.snapshot(run["id"])["execution"]["checks"]["browser"], "not_run")

    def test_tool_trace_survives_restore_without_repeating_calls(self):
        first = self.start_run()
        self.start_run()
        history = self.runtime.events(first["id"])
        trace = history[1]["payload"].get("toolCalls", [])
        self.assertEqual([entry["tool"] for entry in trace], ["inspect_contract", "propose_variants"])
        self.assertIn("listDocuments", trace[0]["result"])
        self.assertIn("getDocument", trace[0]["result"])
        self.assertNotIn(first["requirement"], json.dumps(trace, ensure_ascii=False))
        selected = self.runtime.submit_decision(first["id"], "layout-choice", 1, "B")
        edited = self.runtime.revise(first["id"], selected["activeRevision"]["id"], "突出失败原因", False)
        self.runtime.revise(first["id"], edited["activeRevision"]["id"], None, True)
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        restored = self.runtime.events(first["id"])
        self.assertEqual(restored[:3], history)
        self.assertEqual(len(restored), 7)
        edit = restored[5]["payload"]["toolCalls"][0]
        self.assertEqual(edit["tool"], "render_revision")
        self.assertIn("/detail/emphasizeFailure", edit["input"])
        self.assertNotIn("toolCalls", restored[6]["payload"])

    def test_replay_and_repeated_edits_do_not_consume_adapter_calls(self):
        calls = []

        class RecordingAdapter(FixedAdapter):
            def next_call(self, stage, instruction, observation):
                calls.append((stage, observation))
                return super().next_call(stage, instruction, observation)

        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path, adapter=RecordingAdapter())
        run = self.start_run()
        self.start_run()
        self.assertEqual(calls, [("design", {}), ("design", {"operations": ["listDocuments", "getDocument"]})])
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        edited = self.runtime.revise(run["id"], selected["activeRevision"]["id"], "突出失败原因", False)
        with self.assertRaises(RuntimeConflict):
            self.runtime.revise(run["id"], edited["activeRevision"]["id"], "突出失败原因", False)
        self.runtime.revise(run["id"], edited["activeRevision"]["id"], None, True)
        self.assertEqual([stage for stage, _ in calls], ["design", "design", "edit"])

    def test_unexpected_tool_or_patch_cannot_persist_a_revision(self):
        class ScriptedAdapter(FixedAdapter):
            response = None

            def next_call(self, stage, instruction, observation):
                return self.response or super().next_call(stage, instruction, observation)

        adapter = ScriptedAdapter()
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path, adapter=adapter)
        adapter.response = ToolCall("propose_variants", {"layouts": ["split", "split"]})
        with self.assertRaisesRegex(ValueError, "inspect_contract"):
            self.start_run()
        adapter.response = None
        run = self.start_run()
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        for patch in [{"path": "/layout", "value": True}, {"path": "/detail/emphasizeFailure", "value": 1},
                      {"path": "/detail/emphasizeFailure", "value": True, "extra": 42}]:
            adapter.response = ToolCall("render_revision", patch)
            with self.assertRaisesRegex(ValueError, "render_revision"):
                self.runtime.revise(run["id"], selected["activeRevision"]["id"], "突出失败原因", False)
        self.assertEqual(self.runtime.snapshot(run["id"]), selected)

    def test_budget_stops_before_extra_call_and_does_not_create_partial_run(self):
        calls = []

        class CountingAdapter(FixedAdapter):
            def next_call(self, stage, instruction, observation):
                calls.append(stage)
                return super().next_call(stage, instruction, observation)

        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path, adapter=CountingAdapter())
        with patch.object(self.runtime.agent, "max_calls", 1):
            with self.assertRaisesRegex(ValueError, "调用次数"):
                self.start_run()
        self.assertEqual(calls, ["design"])
        run = self.start_run()
        self.assertEqual(calls, ["design", "design", "design"])
        self.assertEqual(len(run["candidates"]), 2)

    def test_late_tool_result_is_discarded_and_waiting_time_is_excluded(self):
        class SlowAdapter(FixedAdapter):
            def next_call(self, stage, instruction, observation):
                if stage == "edit":
                    clock.return_value += 600
                return super().next_call(stage, instruction, observation)

        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path, adapter=SlowAdapter())
        with patch("engine.design_agent.monotonic", return_value=0) as clock:
            run = self.start_run()
            clock.return_value = 3600
            selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
            with self.assertRaisesRegex(ValueError, "活动时间"):
                self.runtime.revise(run["id"], selected["activeRevision"]["id"], "突出失败原因", False)
            self.assertEqual(clock.return_value, 4200)
            self.assertEqual(self.runtime.snapshot(run["id"]), selected)

    def use_simulated_responses(self, replies):
        send = Mock(side_effect=replies)
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path, simulation_adapter=ResponsesAdapter("offline-example", send))
        return send

    @staticmethod
    def simulated_reply(name, args):
        return {"status": "completed", "usage": {"input_tokens": 31, "output_tokens": 7},
                "output": [{"type": "function_call", "name": name, "arguments": json.dumps(args)}]}

    def test_simulation_usage_is_scoped_to_run_and_survives_restart(self):
        send = self.use_simulated_responses([self.simulated_reply("recommend_layout", {"choice": "A"}),
                                            self.simulated_reply("highlight_failure", {}),
                                            self.simulated_reply("recommend_layout", {"choice": "B"})])
        run = self.start_run()
        self.assertEqual(run["mode"], "simulated")
        self.assertEqual([candidate["mode"] for candidate in run["candidates"]], ["simulated", "simulated"])
        self.assertEqual([candidate["layout"] for candidate in run["candidates"]], ["split", "table-drawer"])
        self.assertEqual(self.start_run(), run)
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        edited = self.runtime.revise(run["id"], selected["activeRevision"]["id"], "突出失败原因", False)
        restored = self.runtime.revise(run["id"], edited["activeRevision"]["id"], None, True)
        for snapshot, count in ((run, 1), (selected, 1), (edited, 2), (restored, 2), (self.start_run("other"), 1)):
            self.assertEqual(snapshot["execution"], {
                "modelCalls": 0, "checks": {"build": "not_run", "browser": "not_run"},
                "simulation": {"calls": count, "inputTokens": 31 * count, "outputTokens": 7 * count, "unreportedUsage": 0},
            })
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        self.assertEqual(self.runtime.snapshot(run["id"]), restored)
        self.assertEqual(self.runtime.events(run["id"])[4]["payload"]["mode"], "simulated")
        with self.assertRaisesRegex(RuntimeConflict, "模拟模型"):
            self.runtime.revise(run["id"], restored["activeRevision"]["id"], "突出失败原因", False)
        self.assertEqual(send.call_count, 3)

    def test_existing_fixed_task_never_uses_simulated_adapter(self):
        run = self.start_run()
        send = self.use_simulated_responses([])
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        edited = self.runtime.revise(run["id"], selected["activeRevision"]["id"], "突出失败原因", False)
        self.assertEqual(edited["mode"], "fixed")
        self.assertEqual(edited["activeRevision"]["mode"], "fixed")
        self.assertEqual(edited["execution"], run["execution"])
        send.assert_not_called()

    def test_simulated_edit_timeout_records_attempt_without_new_revision(self):
        self.use_simulated_responses([self.simulated_reply("recommend_layout", {"choice": "B"}), TimeoutError("private")])
        run = self.start_run()
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        with self.assertRaisesRegex(RuntimeError, "结果未知"):
            self.runtime.revise(run["id"], selected["activeRevision"]["id"], "突出失败原因", False)
        snapshot = self.runtime.snapshot(run["id"])
        self.assertEqual(snapshot["activeRevision"], selected["activeRevision"])
        self.assertEqual(snapshot["execution"]["simulation"], {
            "calls": 2, "inputTokens": 31, "outputTokens": 7, "unreportedUsage": 1,
        })
        event = self.runtime.events(run["id"])[-1]
        self.assertEqual(event["kind"], "simulation.rejected")
        self.assertEqual(event["payload"]["simulatedCalls"], [
            {"stage": "edit", "status": "unknown", "inputTokens": None, "outputTokens": None},
        ])
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        self.assertEqual(self.runtime.snapshot(run["id"]), snapshot)
        self.assertEqual(self.runtime.events(run["id"])[-1], event)

    def test_live_mode_requires_approval_and_injected_adapter(self):
        project = self.runtime.create_project("文档管理")
        contract = self.runtime.import_contract(project["id"], DOCUMENT, MAPPING)
        with self.assertRaisesRegex(RuntimeConflict, "审批"):
            self.runtime.start_run(project["id"], contract["id"], "优先使用 B 分栏", "live-no-approval", mode="live")
        approval = self.runtime.create_live_approval(project["id"], "deepseek-flash", 2, 50000,
                                                     ["requirement", "operation_names", "tool_definitions"])
        self.assertEqual(approval["status"], "ready")
        with self.assertRaisesRegex(RuntimeConflict, "尚未接入"):
            self.runtime.start_run(project["id"], contract["id"], "优先使用 B 分栏", "live-no-adapter",
                                   mode="live", approval_id=approval["id"])
        self.assertEqual(self.runtime.live_approval(approval["id"])["status"], "ready")

    def prepare_review(self, max_calls=5):
        approval = self.runtime.create_live_approval(self.project["id"], "deepseek-flash", max_calls, 50000,
                                                     ["requirement", "operation_names", "tool_definitions"])
        self.approval_id = approval["id"]
        return self.runtime.preview_model(self.approval_id, "优先 B", contract_id=self.contract["id"], request_key="r1")

    def reviewed_start(self, ticket, instruction="优先 B"):
        return self.runtime.start_run(self.project["id"], self.contract["id"], instruction, "r1", mode="review",
                                      approval_id=self.approval_id, confirmation=ticket)

    def test_review_binds_payload_and_requires_fresh_confirmation_per_edit(self):
        preview = self.prepare_review(max_calls=2)
        self.assertEqual(preview["reservedMicroCny"], 18432)
        self.assertEqual(json.loads(preview["payload"]["input"]), {
            "instruction": "优先 B", "operations": ["listDocuments", "getDocument"]})
        ticket = preview["confirmation"]
        for wrong, text in ((None, "优先 B"), (ticket, "篡改需求")):
            with self.assertRaises(RuntimeConflict):
                self.reviewed_start(wrong, text)
        run = self.reviewed_start(ticket)
        self.assertEqual(self.reviewed_start(ticket), run)
        with self.assertRaises(RuntimeConflict):
            self.reviewed_start(ticket, "改变需求")
        self.assertEqual(run["execution"]["modelCalls"], 0)
        self.assertEqual(run["execution"]["review"]["calls"], 1)
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        base = selected["activeRevision"]["id"]
        with self.assertRaises(RuntimeConflict):
            self.runtime.revise(run["id"], base, "突出失败原因", False, confirmation=ticket)
        preview = self.runtime.preview_model(self.approval_id, "突出失败原因", base_id=base)
        edited = self.runtime.revise(run["id"], base, "突出失败原因", False, confirmation=preview["confirmation"])
        restored = self.runtime.revise(run["id"], edited["activeRevision"]["id"], None, True)
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        self.assertEqual(self.runtime.snapshot(run["id"]), restored)
        self.assertEqual(restored["execution"]["review"]["calls"], 2)
        with self.assertRaisesRegex(ValueError, "调用上限"):
            self.runtime.preview_model(self.approval_id, "突出失败原因", base_id=restored["activeRevision"]["id"])

    def test_review_ticket_can_be_replaced_cancelled_or_expire(self):
        first = self.prepare_review()["confirmation"]
        second = self.runtime.preview_model(self.approval_id, "优先 B", contract_id=self.contract["id"],
                                            request_key="r1")["confirmation"]
        with self.assertRaises(RuntimeConflict):
            self.reviewed_start(first)
        self.runtime.dismiss_preview(self.approval_id, second)
        with self.assertRaises(RuntimeConflict):
            self.reviewed_start(second)
        with patch("engine.live_policy.time.time", return_value=10):
            expired = self.runtime.preview_model(self.approval_id, "优先 B", contract_id=self.contract["id"],
                                                 request_key="r1")["confirmation"]
        with self.assertRaises(RuntimeConflict):
            self.reviewed_start(expired)
        other = self.runtime.create_project("另一个项目")
        contract = self.runtime.import_contract(other["id"], DOCUMENT, MAPPING)
        with self.assertRaises(RuntimeConflict):
            self.runtime.preview_model(self.approval_id, "优先 B", contract_id=contract["id"], request_key="r1")
        self.assertEqual(self.runtime.live_approval(self.approval_id)["calls"], 0)

    def test_review_rejection_is_counted_once_without_changing_the_selected_revision(self):
        run = self.reviewed_start(self.prepare_review()["confirmation"])
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        base = selected["activeRevision"]["id"]
        ticket = self.runtime.preview_model(self.approval_id, "不支持的操作", base_id=base)["confirmation"]
        with self.assertRaisesRegex(ValueError, "超出可用工具"):
            self.runtime.revise(run["id"], base, "不支持的操作", False, confirmation=ticket)
        with self.assertRaises(RuntimeConflict):
            self.runtime.revise(run["id"], base, "不支持的操作", False, confirmation=ticket)
        snapshot = self.runtime.snapshot(run["id"])
        self.assertEqual(snapshot["activeRevision"], selected["activeRevision"])
        self.assertEqual(snapshot["execution"]["review"]["calls"], 2)
        self.assertEqual(snapshot["lastEventSeq"], 6)
        self.assertNotIn(ticket, json.dumps(snapshot))

    def test_review_timeout_blocks_after_restart_without_leaking_text(self):
        ticket = self.prepare_review()["confirmation"]
        with patch("engine.live_policy.review_response", side_effect=TimeoutError("private")) as send:
            with self.assertRaisesRegex(RuntimeError, "未知"):
                self.reviewed_start(ticket)
            send.assert_called_once()
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        record = self.runtime.live_approval(self.approval_id)
        self.assertEqual(record["unreportedUsage"], 1)
        self.assertEqual(record["status"], "blocked")
        self.assertNotIn("private", json.dumps(record))
        with self.assertRaises(ValueError):
            self.reviewed_start(ticket)

    def test_review_interruption_retains_pending_reservation_and_disables_retry(self):
        run = self.reviewed_start(self.prepare_review()["confirmation"])
        selected = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        base = selected["activeRevision"]["id"]
        preview = self.runtime.preview_model(self.approval_id, "突出失败原因", base_id=base)
        with patch("engine.live_policy.review_response", side_effect=InterruptedError("private")):
            with self.assertRaisesRegex(RuntimeError, "未知"):
                self.runtime.revise(run["id"], base, "突出失败原因", False, confirmation=preview["confirmation"])
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        after = self.runtime.snapshot(run["id"])
        self.assertEqual(after["activeRevision"], selected["activeRevision"])
        self.assertEqual(after["execution"]["review"]["status"], "blocked")
        self.assertEqual(after["execution"]["review"]["calls"], 2)
        with self.assertRaisesRegex(ValueError, "用量"):
            self.runtime.preview_model(self.approval_id, "突出失败原因", base_id=base)

    def test_unsettled_review_is_already_persistent_before_dispatch(self):
        ticket = self.prepare_review()["confirmation"]

        def check_reservation(payload):
            observer = TaskRuntime(self.db_path)
            try:
                snapshot = observer.live_approval(self.approval_id)
                self.assertEqual(snapshot["status"], "blocked")
                self.assertEqual(snapshot["attempts"][0]["status"], "pending")
            finally:
                observer.close()
            raise SystemExit

        with patch("engine.live_policy.review_response", side_effect=check_reservation), self.assertRaises(SystemExit):
            self.reviewed_start(ticket)
        self.close_runtime()
        self.runtime = TaskRuntime(self.db_path)
        record = self.runtime.live_approval(self.approval_id)
        self.assertEqual(record["unreportedUsage"], 1)
        self.assertEqual(record["status"], "blocked")

    def test_overrun_stops_review_even_when_the_tool_response_is_valid(self):
        ticket = self.prepare_review()["confirmation"]
        reply = self.simulated_reply("recommend_layout", {"choice": "B"})
        reply["usage"]["input_tokens"] = 8193
        with patch("engine.live_policy.review_response", return_value=reply):
            with self.assertRaisesRegex(ValueError, "超出预留"):
                self.reviewed_start(ticket)
        record = self.runtime.live_approval(self.approval_id)
        self.assertEqual(record["status"], "blocked")
        self.assertEqual(record["spentMicroCny"], 8193 * 2 + 7 * 8)

    def test_unknown_entities_are_explicit_errors(self):
        with self.assertRaises(KeyError):
            self.runtime.snapshot("run-missing")
        with self.assertRaises(KeyError):
            self.runtime.events("run-missing")


if __name__ == "__main__":
    unittest.main()
