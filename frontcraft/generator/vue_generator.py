"""Render a constrained PageSpec as a standalone Vue single-file component."""

from __future__ import annotations

import json
from typing import Any

from engine.natural_language_spec import validate_ticket_page_spec
from engine.page_spec import normalize_page_spec


class GenerationError(ValueError):
    """A PageSpec cannot be rendered, identified by its JSON Pointer."""

    def __init__(self, message: str, path: str) -> None:
        super().__init__(f"{message} at {path}")
        self.path = path


def render_vue_page(spec: dict[str, Any]) -> str:
    """Render one Vue SFC from the validated, fixed PageSpec shape."""
    if not isinstance(spec, dict) or spec.get("schemaVersion") != 1:
        raise GenerationError("Only PageSpec version 1 is supported", "#/schemaVersion")
    spec = normalize_page_spec(spec)
    if spec.get("layout") not in {"split", "table-drawer"}:
        raise GenerationError("Unsupported page layout", "#/layout")
    for key in ("api", "bindings", "filters", "pagination", "statusLabels", "detail"):
        if key not in spec:
            raise GenerationError(f"PageSpec requires {key}", f"#/{key}")

    emphasize = spec["detail"].get("emphasizeFailure", False)
    if not isinstance(emphasize, bool):
        raise GenerationError("Failure emphasis must be boolean", "#/detail/emphasizeFailure")
    reason_binding = ''
    reason_style = ''
    if emphasize:
        reason_binding = ' :class="{ emphasized: Boolean(valueAt(selectedDocument, pageSpec.bindings.errorMessage)) }"'
        reason_style = '.failure-reason.emphasized { border-left: 4px solid #b74840; background: #ffebe6; color: #812d25; font-size: 16px; font-weight: 700; overflow-wrap: anywhere; }\n'

    density_class = ''
    display_reason_class = ''
    display_style = ''
    if "presentation" in spec:
        if not validate_ticket_page_spec(spec):
            raise GenerationError("Unsupported ticket presentation", "#/presentation")
        display = spec["presentation"]
        if display.get("listDensity") == "compact":
            density_class = ' ticket-density-compact'
            display_style += (
                '.ticket-density-compact .document-row { min-height: 44px; padding: 2px 6px; gap: 6px; }\n'
                '.ticket-density-compact .document-row:focus-visible { outline-offset: -2px; }\n'
                '.ticket-density-compact .document-name { overflow-wrap: anywhere; }\n'
            )
        if display.get("reasonEmphasis") == "prominent":
            display_reason_class = ' ticket-reason-prominent'
            display_style += (
                '.failure-reason.ticket-reason-prominent { border-inline-start: 4px solid #197653;'
                ' background: #e6f4ed; color: #173c30; font-weight: 650; overflow-wrap: anywhere; }\n'
            )

    serialized_spec = json.dumps(spec, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    layout = spec["layout"]
    return f'''<script setup lang="ts">
import {{ computed, onMounted, onUnmounted, ref }} from 'vue'

const pageSpec = {serialized_spec} as const
const query = ref<Record<string, string>>(Object.fromEntries(pageSpec.filters.map((filter) => [filter.parameter, ''])))
const rows = ref<Record<string, unknown>[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 10
const loading = ref(false)
const loadError = ref('')
const selectedId = ref<string | null>(null)
const selectedDocument = ref<Record<string, unknown> | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const detailPanel = ref<HTMLElement | null>(null)
const wideScreen = window.matchMedia(`(min-width: ${{pageSpec.compactBelow}}px)`)
const wide = ref(wideScreen.matches)
const persistentDetail = computed(() => String(pageSpec.layout) === 'split' && wide.value)
let listRequestSequence = 0
let detailRequestSequence = 0

const selectedPageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))

function valueAt(record: Record<string, unknown> | null, path: string): unknown {{
  if (!record) return undefined
  return path.split('.').reduce<unknown>((value, part) => {{
    if (typeof value !== 'object' || value === null) return undefined
    return (value as Record<string, unknown>)[part]
  }}, record)
}}

function documentId(record: Record<string, unknown>): string {{
  return String(valueAt(record, pageSpec.bindings.id) ?? '')
}}

function statusLabel(record: Record<string, unknown>): string {{
  const status = String(valueAt(record, pageSpec.bindings.status) ?? '')
  return pageSpec.statusLabels[status as keyof typeof pageSpec.statusLabels] ?? status
}}

function queryValue(parameter: string): string {{
  return query.value[parameter] ?? ''
}}

async function loadDocuments(): Promise<void> {{
  const requestSequence = ++listRequestSequence
  loading.value = true
  loadError.value = ''
  const url = new URL(pageSpec.api.listPath, window.location.origin)
  for (const filter of pageSpec.filters) {{
    const value = queryValue(filter.parameter)
    if (value) url.searchParams.set(filter.parameter, value)
  }}
  url.searchParams.set(pageSpec.pagination.pageParameter, String(page.value))
  url.searchParams.set(pageSpec.pagination.sizeParameter, String(pageSize))

  try {{
    const response = await fetch(url)
    if (!response.ok) throw new Error(`HTTP ${{response.status}}`)
    const payload = await response.json() as Record<string, unknown>
    const nextRows = valueAt(payload, pageSpec.pagination.recordsPath) as Record<string, unknown>[] | undefined
    const nextTotal = valueAt(payload, pageSpec.pagination.totalPath)
    if (!Array.isArray(nextRows) || typeof nextTotal !== 'number') throw new Error('响应不符合已确认的字段映射')
    if (requestSequence !== listRequestSequence) return
    rows.value = nextRows
    total.value = nextTotal
    if (!nextRows.some((row) => documentId(row) === selectedId.value)) {{
      const nextId = nextRows[0] ? documentId(nextRows[0]) : null
      if (nextId && persistentDetail.value) await selectDocument(nextId)
      else {{
        selectedId.value = null
        selectedDocument.value = null
        detailRequestSequence++
        detailLoading.value = false
        detailError.value = ''
      }}
    }}
  }} catch (error) {{
    if (requestSequence === listRequestSequence) loadError.value = error instanceof Error ? error.message : '列表请求失败'
  }} finally {{
    if (requestSequence === listRequestSequence) loading.value = false
  }}
}}

async function selectDocument(id: string): Promise<void> {{
  selectedId.value = id
  detailLoading.value = true
  detailError.value = ''
  const requestSequence = ++detailRequestSequence
  try {{
    const detailPath = pageSpec.api.detailPath.replace('{{id}}', encodeURIComponent(id))
    const response = await fetch(new URL(detailPath, window.location.origin))
    if (!response.ok) throw new Error(`HTTP ${{response.status}}`)
    const document = await response.json() as Record<string, unknown>
    if (requestSequence === detailRequestSequence) selectedDocument.value = document
  }} catch (error) {{
    if (requestSequence === detailRequestSequence) detailError.value = error instanceof Error ? error.message : '详情请求失败'
  }} finally {{
    if (requestSequence === detailRequestSequence) detailLoading.value = false
  }}
}}

async function searchDocuments(): Promise<void> {{
  page.value = 1
  await loadDocuments()
}}

async function changePage(nextPage: number): Promise<void> {{
  if (nextPage < 1 || nextPage > selectedPageCount.value) return
  page.value = nextPage
  await loadDocuments()
}}

function openDetail(id: string): void {{
  if (detailPanel.value instanceof HTMLDialogElement) detailPanel.value.showModal()
  void selectDocument(id)
}}

function updateLayout(): void {{
  wide.value = wideScreen.matches
  if (persistentDetail.value && !selectedId.value && rows.value.length) {{
    void selectDocument(documentId(rows.value[0]))
  }}
}}

onMounted(() => {{
  wideScreen.addEventListener('change', updateLayout)
  void loadDocuments()
}})
onUnmounted(() => wideScreen.removeEventListener('change', updateLayout))
</script>

<template>
  <main class="document-page layout-{layout}">
    <header class="page-heading">
      <div><p class="eyebrow">{{{{ pageSpec.page.eyebrow }}}}</p><h1>{{{{ pageSpec.page.title }}}}</h1><p class="description">{{{{ pageSpec.page.description }}}}</p></div>
      <span class="record-count">{{{{ total }}}} 条记录</span>
    </header>

    <form class="filters" @submit.prevent="searchDocuments">
      <label v-for="filter in pageSpec.filters" :key="filter.id" class="filter-control">
        <span>{{{{ filter.field === 'name' ? pageSpec.page.nameLabel : pageSpec.page.statusLabel }}}}</span>
        <input v-if="filter.control === 'text'" v-model="query[filter.parameter]" :aria-label="String(filter.field)" :placeholder="pageSpec.page.searchPlaceholder">
        <select v-else v-model="query[filter.parameter]" :aria-label="String(filter.field)">
          <option value="">{{{{ pageSpec.page.allStatuses }}}}</option>
          <option v-for="option in filter.options" :key="option" :value="option">{{{{ pageSpec.statusLabels[option] }}}}</option>
        </select>
      </label>
      <button class="primary-button" type="submit">{{{{ pageSpec.page.searchAction }}}}</button>
    </form>

    <p v-if="loadError" class="error-banner" role="alert">列表加载失败：{{{{ loadError }}}} <button type="button" @click="loadDocuments">重试</button></p>
    <p v-else-if="loading && rows.length === 0" class="state-message" role="status">正在加载{{{{ pageSpec.page.plural }}}}…</p>
    <p v-else-if="!loading && rows.length === 0" class="state-message">没有匹配的{{{{ pageSpec.page.plural }}}}。</p>

    <section v-else class="content-grid">
      <div class="results-panel">
        <template v-if="String(pageSpec.layout) === 'table-drawer'">
          <div class="table-scroll"><table><thead><tr><th>{{{{ pageSpec.page.nameLabel }}}}</th><th>{{{{ pageSpec.page.statusLabel }}}}</th><th>{{{{ pageSpec.page.updatedAtLabel }}}}</th><th>{{{{ pageSpec.page.operationLabel }}}}</th></tr></thead>
            <tbody><tr v-for="row in rows" :key="documentId(row)" :class="{{ selected: documentId(row) === selectedId }}">
              <td class="document-name" :title="String(valueAt(row, pageSpec.bindings.name))">{{{{ valueAt(row, pageSpec.bindings.name) }}}}</td>
              <td><span class="status" :data-status="String(valueAt(row, pageSpec.bindings.status))">{{{{ statusLabel(row) }}}}</span></td>
              <td>{{{{ valueAt(row, pageSpec.bindings.updatedAt) }}}}</td>
              <td><button class="text-button" type="button" @click="openDetail(documentId(row))">查看详情</button></td>
            </tr></tbody></table></div>
        </template>
        <ul v-else class="document-list{density_class}"><li v-for="row in rows" :key="documentId(row)" :class="{{ selected: documentId(row) === selectedId }}">
          <button class="document-row" type="button" @click="openDetail(documentId(row))">
            <span class="document-name" :title="String(valueAt(row, pageSpec.bindings.name))">{{{{ valueAt(row, pageSpec.bindings.name) }}}}</span>
            <span class="status" :data-status="String(valueAt(row, pageSpec.bindings.status))">{{{{ statusLabel(row) }}}}</span>
          </button>
        </li></ul>

        <nav class="pagination" :aria-label="`${{pageSpec.page.plural}}分页`"><span>第 {{{{ page }}}} / {{{{ selectedPageCount }}}} 页</span><div>
          <button type="button" :disabled="page <= 1" @click="changePage(page - 1)">上一页</button>
          <button type="button" :disabled="page >= selectedPageCount" @click="changePage(page + 1)">下一页</button>
        </div></nav>
      </div>

      <component :is="persistentDetail ? 'aside' : 'dialog'" ref="detailPanel" class="detail-panel" :aria-label="`${{pageSpec.page.singular}}详情`">
        <form v-if="!persistentDetail" method="dialog">
          <button class="close-detail" type="submit" aria-label="关闭详情">×</button>
        </form>
        <p v-if="detailLoading" class="state-message" role="status">正在加载详情…</p>
        <p v-else-if="detailError" class="error-banner" role="alert">详情加载失败：{{{{ detailError }}}} <button type="button" @click="selectedId && selectDocument(selectedId)">重试详情</button></p>
        <template v-else-if="selectedDocument">
          <p class="eyebrow">{{{{ pageSpec.page.detailEyebrow }}}}</p>
          <h2>{{{{ valueAt(selectedDocument, pageSpec.bindings.name) }}}}</h2>
          <span class="status" :data-status="String(valueAt(selectedDocument, pageSpec.bindings.status))">{{{{ statusLabel(selectedDocument) }}}}</span>
          <div class="detail-divider"></div>
          <h3>{{{{ pageSpec.page.reasonLabel }}}}</h3>
          <p class="failure-reason{display_reason_class}"{reason_binding}>{{{{ valueAt(selectedDocument, pageSpec.bindings.errorMessage) || pageSpec.page.noReason }}}}</p>
          <p class="document-id">{{{{ pageSpec.page.idLabel }}}}　{{{{ valueAt(selectedDocument, pageSpec.bindings.id) }}}}</p>
        </template>
        <p v-else class="state-message">选择一项{{{{ pageSpec.page.singular }}}}查看详情。</p>
      </component>
    </section>
  </main>
</template>

<style scoped>
.document-page {{ --ink: #17251f; --muted: #77817b; --line: #e5e9e4; --green: #197653; --red: #b74840; color: var(--ink); max-width: 1120px; margin: 0 auto; padding: 28px; font: 14px/1.5 Inter, "Segoe UI", sans-serif; }}
.page-heading {{ display: flex; align-items: end; justify-content: space-between; margin-bottom: 22px; }}
h1 {{ margin: 2px 0; font-size: 28px; }} h2 {{ overflow-wrap: anywhere; font-size: 18px; }} h3 {{ font-size: 12px; }}
.eyebrow,.description,.record-count,.document-id {{ color: var(--muted); }} .eyebrow {{ font-size: 11px; letter-spacing: .08em; }}
.filters {{ display: flex; align-items: end; gap: 10px; margin-bottom: 16px; }} .filter-control {{ display: grid; gap: 5px; color: var(--muted); font-size: 11px; }}
input,select,button {{ box-sizing: border-box; min-height: 36px; border: 1px solid var(--line); border-radius: 7px; background: white; padding: 0 10px; color: var(--ink); font: inherit; }}
input {{ min-width: 220px; }} button {{ cursor: pointer; }} button:disabled {{ cursor: not-allowed; opacity: .48; }} .primary-button {{ background: #1b4938; color: white; border-color: #1b4938; }}
.content-grid {{ display: grid; grid-template-columns: minmax(0,1.2fr) minmax(270px,.8fr); gap: 14px; }}
.layout-table-drawer .content-grid {{ display: block; }} .results-panel,.detail-panel,.table-scroll,.document-list {{ border: 1px solid var(--line); border-radius: 9px; background: white; }}
.table-scroll {{ overflow: auto; }} table {{ width: 100%; border-collapse: collapse; text-align: left; }} th,td {{ padding: 11px 12px; border-bottom: 1px solid var(--line); white-space: nowrap; }} th {{ color: var(--muted); font-size: 11px; }}
.document-list {{ list-style: none; margin: 0; padding: 0; overflow: hidden; }} .document-list li+li {{ border-top: 1px solid var(--line); }}
.document-row {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%; border: 0; border-radius: 0; text-align: left; }}
.selected .document-row {{ background: inherit; }}
.document-name {{ min-width: 0; max-width: 300px; overflow: hidden; text-overflow: ellipsis; font-weight: 650; }} tr.selected,li.selected {{ background: #f2f8f4; }}
.status {{ display: inline-flex; border-radius: 999px; background: #edf2f7; padding: 4px 9px; font-size: 11px; white-space: nowrap; }}
.status[data-status="FAILED"] {{ color: var(--red); background: #fff0ed; }} .status[data-status="READY"] {{ color: var(--green); background: #e6f4ed; }}
.status[data-status="PENDING"] {{ color: #a76b1d; background: #fff5e5; }} .status[data-status="PROCESSING"] {{ color: #526b88; background: #edf2f7; }}
.detail-panel {{ position: relative; min-width: 0; padding: 18px; }} .close-detail {{ position: absolute; right: 10px; top: 10px; }}
.detail-divider {{ height: 1px; margin: 16px 0; background: var(--line); }} .failure-reason {{ padding: 12px; border: 1px solid #f1dad6; border-radius: 7px; background: #fff7f5; color: #91423c; }}
{reason_style}{display_style}.pagination {{ display: flex; align-items: center; justify-content: space-between; padding: 12px 2px; color: var(--muted); font-size: 12px; }} .pagination div {{ display: flex; gap: 6px; }}
.error-banner {{ padding: 10px; border-radius: 7px; color: #91423c; background: #fff0ed; }} .state-message {{ padding: 20px; color: var(--muted); }} .text-button {{ border: 0; color: var(--green); }}
dialog.detail-panel {{ position: fixed; inset: 16px 16px 16px auto; margin: 0; width: min(420px, 46vw); box-sizing: border-box; max-height: none; height: calc(100% - 32px); color: inherit; overflow: auto; box-shadow: 0 12px 48px #10251e33; }}
dialog.detail-panel::backdrop {{ background: #10251e40; }}
@media (max-width: {spec['compactBelow'] - 1}px) {{
  .content-grid {{ grid-template-columns: minmax(0,1fr); }}
  dialog.detail-panel {{ inset: auto 16px 16px; width: auto; height: auto; max-height: 72vh; }}
}}
@media (max-width: 640px) {{
  .document-page {{ padding: 16px; }} .page-heading {{ align-items: start; }} .filters {{ flex-wrap: wrap; }} .filter-control {{ flex: 1 1 100%; }} input,select {{ width: 100%; }}
  table,tbody {{ display: block; }} thead {{ display: none; }} tr {{ display: grid; grid-template-columns: minmax(0,1fr) auto; align-items: center; gap: 4px 8px; padding: 10px; border-bottom: 1px solid var(--line); }}
  th,td {{ border: 0; padding: 0; }}
  td:nth-child(3) {{ grid-area: 2 / 1 / 3 / 2; color: var(--muted); font-size: 11px; }} td:last-child {{ grid-area: 2 / 2 / 3 / 3; }}
}}
</style>
'''
