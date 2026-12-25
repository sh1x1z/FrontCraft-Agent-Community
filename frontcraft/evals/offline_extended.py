"""Run independently named, fixed loopback HTTP assertions for the extended suite."""

import unittest
from pathlib import Path


CHECKS = {
    'missing-status-labels': ('test_http_api.py', 'test_contract_import_reports_unresolved_mapping_and_accepts_manual_retry'),
    'undocumented-status': ('test_http_api.py', 'test_contract_without_status_description_preserves_explicit_labels_in_b'),
    'missing-status-enum': ('test_http_api.py', 'test_contract_without_status_enum_accepts_explicit_options_on_retry'),
    'combined-document-query': ('test_sample_api.py', 'test_filter_and_pagination_match_page_contract'),
    'document-detail-lookup': ('test_sample_api.py', 'test_detail_lookup_and_unknown_id'),
    'latest-build-export-gate': ('test_http_api.py', 'test_current_revision_export_requires_latest_matching_passed_build'),
    'filtered-page-past-end': ('test_sample_api.py', 'test_filtered_page_beyond_last_keeps_match_total'),
    'duplicate-status-filter': ('test_sample_api.py', 'test_rejects_duplicate_status_then_accepts_single_filter'),
    'nullable-failure-detail': ('test_sample_api.py', 'test_failed_document_preserves_explicit_null_reason_in_list_and_detail'),
    'project-scoped-request-key': ('test_http_api.py', 'test_request_key_replay_is_scoped_to_each_project'),
    'reconnect-stale-event-header': ('test_http_api.py', 'test_follow_uses_newer_query_cursor_instead_of_stale_header'),
    'restored-revision-export-gate': ('test_http_api.py', 'test_restored_revision_cannot_reuse_original_build_even_with_same_source'),
    'ticket-records-object': ('test_http_api.py', 'test_ticket_rejects_records_mapping_to_container_object'),
    'ticket-total-array': ('test_http_api.py', 'test_ticket_rejects_total_mapping_to_records_array'),
    'ticket-pagination-string': ('test_http_api.py', 'test_ticket_rejects_string_page_size_parameter'),
    'ticket-detail-missing-binding': ('test_http_api.py', 'test_ticket_rejects_reason_mapped_only_in_list_schema'),
    'ticket-optional-reason-omitted': ('test_http_api.py', 'test_ticket_can_omit_optional_reason_without_fallback_binding'),
    'ticket-nested-subject-source': ('test_http_api.py', 'test_ticket_preserves_nested_subject_binding_and_source'),
    'ticket-select-without-enum': ('test_http_api.py', 'test_ticket_rejects_select_without_enum_on_subject'),
    'ticket-vendor-json-response': ('test_http_api.py', 'test_ticket_import_accepts_vendor_json_and_preserves_media_source'),
    'stale-decision-retry': ('test_http_api.py', 'test_stale_pending_decision_does_not_consume_valid_decision'),
    'concurrent-run-retry': ('test_http_api.py', 'test_concurrent_same_key_start_returns_one_new_run_and_timeline'),
    'cancelled-run-new-key': ('test_http_api.py', 'test_cancelled_run_replays_original_key_but_new_key_can_complete'),
    'active-run-export-switch': ('test_http_api.py', 'test_export_of_passed_run_stops_when_another_run_becomes_active'),
    'export-bytes-after-restart': ('test_http_api.py', 'test_same_revision_zip_bytes_survive_api_restart_without_rebuild'),
    'document-page-size-limit': ('test_sample_api.py', 'test_list_accepts_maximum_page_size_and_rejects_next_integer'),
    'document-name-case-insensitive': ('test_sample_api.py', 'test_name_query_matches_case_insensitively_without_changing_original_names'),
    'ticket-operation-parameter-ref': ('test_http_api.py', 'test_ticket_resolves_operation_parameter_ref_and_keeps_usage_pointer'),
    'ticket-alternate-success-response': ('test_http_api.py', 'test_ticket_falls_back_to_json_success_response_after_non_json_200'),
    'ticket-detail-placeholder-retry': ('test_http_api.py', 'test_ticket_reports_unsupported_detail_placeholder_and_accepts_corrected_contract'),
    'concurrent-revision-edit': ('test_http_api.py', 'test_concurrent_edits_from_same_base_create_only_one_revision_event'),
    'cancel-waiting-run-isolation': ('test_http_api.py', 'test_cancelling_waiting_run_does_not_clear_other_runs_current_revision'),
    'inactive-run-edit-gate': ('test_http_api.py', 'test_superseded_run_cannot_be_edited_even_with_its_latest_base'),
    'revision-events-replay': ('test_http_api.py', 'test_sse_replays_edit_and_restore_with_matching_revision_lineage'),
    'edited-revision-zip': ('test_http_api.py', 'test_edited_revision_zip_contains_current_style_and_unchanged_lockfile'),
    'document-timestamp-tie-pages': ('test_sample_api.py', 'test_equal_timestamps_keep_stable_order_across_page_boundary'),
}


def execute(case_id, folder):
    module, name = CHECKS[case_id]
    loader = unittest.TestLoader()
    loader.testNamePatterns = [f'*.{name}']
    tests = loader.discover(str(Path(__file__).resolve().parents[1] / 'tests'), pattern=module)
    log = folder / 'http-tests.txt'
    with log.open('w', encoding='utf-8') as stream:
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(tests)
    if result.testsRun != 1:
        raise AssertionError(f'Expected exactly one HTTP check for {case_id}; see {log.name}')
    if not result.wasSuccessful() or result.skipped or result.expectedFailures:
        raise AssertionError(f'HTTP check failed or skipped for {case_id}; see {log.name}')
    return {'tests': result.testsRun, 'check': name, 'evidence': log.name}
