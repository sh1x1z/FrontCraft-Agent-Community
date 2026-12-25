<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'

type RecordRow = Record<string, unknown>
type Filter = { field: string; parameter: string; control: 'text' | 'select'; options?: (string | number)[] }
export type ExternalPageSpec = {
  compactBelow: number
  presentation?: { listDensity?: 'compact'; reasonEmphasis?: 'prominent' }
  page: Record<string, string>
  source: { listOperation: string; detailOperation: string }
  api: { listPath: string; detailPath: string }
  statusLabels: Record<string, string>
  filters: Filter[]
  bindings: Record<string, string>
  pagination: { recordsPath: string; totalPath: string; pageParameter: string; sizeParameter: string }
}
const props = withDefaults(defineProps<{
  spec: ExternalPageSpec; records: RecordRow[]; apiEnabled?: boolean; version?: number
}>(), { apiEnabled: false })
const presentation = computed(() => props.spec.page)
const name = ref('')
const status = ref('')
const page = ref(1)
const apiRows = ref<RecordRow[]>([])
const total = ref(0)
const listLoading = ref(false)
const listError = ref('')
const listLoaded = ref(false)
const selectedId = ref('')
const selectedRecord = ref<RecordRow | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const detailPanel = ref<HTMLElement | null>(null)
const wideScreen = window.matchMedia('(min-width: ' + props.spec.compactBelow + 'px)')
const wide = ref(wideScreen.matches)
let listSequence = 0
let detailSequence = 0
function updateLayout() { wide.value = wideScreen.matches }
wideScreen.addEventListener('change', updateLayout)
onUnmounted(() => wideScreen.removeEventListener('change', updateLayout))

function valueFor(row: RecordRow, role: string): string {
  const binding = props.spec.bindings[role]
  if (!binding) return ''
  let value: unknown = row
  for (const key of binding.split('.')) {
    if (!value || typeof value !== 'object' || !Object.hasOwn(value, key)) return ''
    value = (value as RecordRow)[key]
  }
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}
function valueAt(value: unknown, path: string): unknown {
  return path.split('.').reduce<unknown>((current, segment) => {
    if (typeof current !== 'object' || current === null || !Object.hasOwn(current, segment)) return undefined
    return (current as RecordRow)[segment]
  }, value)
}
function statusLabel(value: string) {
  return Object.hasOwn(props.spec.statusLabels, value) ? props.spec.statusLabels[value] : value
}
const hasName = computed(() => props.spec.filters.some(filter => filter.field === 'name' && filter.control === 'text'))
const statusFilter = computed(() => props.spec.filters.find(filter => filter.field === 'status' && filter.control === 'select'))
const matched = computed(() => props.records.filter(row =>
  (!status.value || valueFor(row, 'status') === status.value) && valueFor(row, 'name').includes(name.value.trim())))
const pageSize = computed(() => props.apiEnabled ? 2 : 3)
const pageCount = computed(() => Math.max(1, Math.ceil((props.apiEnabled ? total.value : matched.value.length) / pageSize.value)))
const visibleRows = computed(() => props.apiEnabled ? apiRows.value
  : matched.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const selected = computed(() => visibleRows.value.find(row => valueFor(row, 'id') === selectedId.value))
const detailRecord = computed(() => props.apiEnabled ? selectedRecord.value : selected.value ?? null)

async function loadDetail(id: string): Promise<void> {
  if (!props.apiEnabled || !id) return
  const sequence = ++detailSequence
  detailLoading.value = true
  detailError.value = ''
  try {
    const detailPath = props.spec.api.detailPath.replace('{id}', encodeURIComponent(id))
    const response = await fetch(detailPath)
    if (!response.ok) throw new Error('详情接口返回 HTTP ' + response.status)
    const value: unknown = await response.json()
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('详情响应格式无效')
    if (sequence === detailSequence && selectedId.value === id) selectedRecord.value = value as RecordRow
  } catch (error) {
    if (sequence === detailSequence && selectedId.value === id) detailError.value = error instanceof Error ? error.message : '详情加载失败'
  } finally {
    if (sequence === detailSequence) detailLoading.value = false
  }
}
async function loadTickets(): Promise<void> {
  if (!props.apiEnabled) return
  const sequence = ++listSequence
  listLoading.value = true
  listError.value = ''
  const url = new URL(props.spec.api.listPath, window.location.origin)
  for (const filter of props.spec.filters) {
    const value = filter.field === 'name' ? name.value.trim() : filter.field === 'status' ? status.value : ''
    if (value) url.searchParams.set(filter.parameter, value)
  }
  url.searchParams.set(props.spec.pagination.pageParameter, String(page.value))
  url.searchParams.set(props.spec.pagination.sizeParameter, String(pageSize.value))
  try {
    const response = await fetch(url)
    if (!response.ok) throw new Error('列表接口返回 HTTP ' + response.status)
    const payload: unknown = await response.json()
    const records = valueAt(payload, props.spec.pagination.recordsPath)
    const count = valueAt(payload, props.spec.pagination.totalPath)
    if (!Array.isArray(records) || typeof count !== 'number' || !Number.isFinite(count)) throw new Error('列表响应不符合已确认的字段映射')
    if (sequence !== listSequence) return
    apiRows.value = records.filter((record): record is RecordRow => Boolean(record) && typeof record === 'object' && !Array.isArray(record))
    total.value = count
    listLoaded.value = true
    const next = apiRows.value.find(row => valueFor(row, 'id') === selectedId.value) ?? apiRows.value[0]
    if (!next) {
      selectedId.value = ''
      selectedRecord.value = null
      detailSequence++
      detailLoading.value = false
      detailError.value = ''
    } else {
      const id = valueFor(next, 'id')
      selectedId.value = id
      void loadDetail(id)
    }
  } catch (error) {
    if (sequence === listSequence) listError.value = error instanceof Error ? error.message : '列表加载失败'
  } finally {
    if (sequence === listSequence) listLoading.value = false
  }
}
watch([name, status], () => {
  if (!props.apiEnabled) return
  if (page.value !== 1) page.value = 1
  else void loadTickets()
})
watch(page, () => { if (props.apiEnabled) void loadTickets() })
watch(() => props.apiEnabled, enabled => {
  listLoaded.value = false
  apiRows.value = []
  total.value = 0
  selectedId.value = ''
  selectedRecord.value = null
  page.value = 1
  if (enabled) void loadTickets()
})
onMounted(() => { if (props.apiEnabled) void loadTickets() })
function openDetail(id: string) {
  selectedId.value = id
  if (props.apiEnabled) void loadDetail(id)
  if (detailPanel.value instanceof HTMLDialogElement) detailPanel.value.showModal()
}
function closeDetail() {
  if (detailPanel.value instanceof HTMLDialogElement) detailPanel.value.close()
}
function changePage(nextPage: number) {
  if (nextPage >= 1 && nextPage <= pageCount.value) page.value = nextPage
}
</script>

<template>
  <section class="external-preview" aria-label="外部 B 预览">
    <p class="eyebrow">B · 列表分栏 <template v-if="apiEnabled || records.length">· 合成数据</template>
      <span v-if="apiEnabled && version"> · 已确认版本 · V{{ version }}</span>
    </p>
    <h2>{{ presentation.title }}</h2>
    <p class="hint">{{ presentation.description }}</p>
    <div v-if="hasName || statusFilter" class="filters">
      <input v-if="hasName" v-model="name" type="search" :aria-label="presentation.nameLabel + '搜索'" :placeholder="presentation.searchPlaceholder">
      <select v-if="statusFilter" v-model="status" aria-label="状态筛选">
        <option value="">{{ presentation.allStatuses }}</option>
        <option v-for="code in statusFilter.options" :key="code" :value="String(code)">{{ statusLabel(String(code)) }}</option>
      </select>
    </div>
    <p v-if="apiEnabled && listLoading && !listLoaded" class="empty" role="status">正在加载{{ presentation.plural }}…</p>
    <p v-else-if="apiEnabled && listError" class="empty" role="alert">
      {{ listError }} <button type="button" @click="loadTickets">重试列表</button>
    </p>
    <div v-else class="split" :class="{ compact: !wide }">
      <section class="record-list"
        :class="{ 'ticket-density-compact': spec.presentation?.listDensity === 'compact' }" :aria-label="presentation.plural">
        <h3>{{ presentation.plural }}</h3>
        <button v-for="row in visibleRows" :key="valueFor(row, 'id')" type="button" class="record"
          :aria-pressed="row === selected" @click="openDetail(valueFor(row, 'id'))">
          <span>{{ valueFor(row, 'name') }}<small>{{ valueFor(row, 'id') }}</small></span>
          <span class="badge">{{ statusLabel(valueFor(row, 'status')) }}</span>
        </button>
        <p v-if="apiEnabled && listLoaded && !visibleRows.length" class="empty">没有匹配的{{ presentation.plural }}。</p>
        <p v-else-if="!apiEnabled && !records.length" class="empty">此契约没有可用的本地示例记录。这里仅预览版型，不连接业务接口。</p>
        <p v-else-if="!apiEnabled && !visibleRows.length" class="empty">没有匹配的{{ presentation.plural }}。</p>
        <div v-if="apiEnabled ? total > 0 : records.length > 0" class="pager">
          <span aria-live="polite">共 {{ apiEnabled ? total : matched.length }} 条 · {{ page }} / {{ pageCount }} 页</span>
          <button type="button" :disabled="page === 1 || listLoading" @click="changePage(page - 1)">上一页</button>
          <button type="button" :disabled="page >= pageCount || listLoading" @click="changePage(page + 1)">下一页</button>
        </div>
      </section>
      <component :is="wide || !selectedId ? 'aside' : 'dialog'" ref="detailPanel" class="detail" :aria-label="presentation.detailEyebrow">
        <button v-if="!wide && selectedId" type="button" class="close" aria-label="关闭详情" @click="closeDetail">×</button>
        <p class="eyebrow">{{ presentation.detailEyebrow }}</p>
        <p v-if="apiEnabled && detailLoading" class="hint" role="status">正在加载详情…</p>
        <p v-else-if="apiEnabled && detailError" class="hint" role="alert">
          {{ detailError }} <button type="button" @click="loadDetail(selectedId)">重试详情</button>
        </p>
        <template v-else-if="detailRecord">
          <h3>{{ valueFor(detailRecord, 'name') }}</h3>
          <dl>
            <div><dt>{{ presentation.idLabel }}</dt><dd>{{ valueFor(detailRecord, 'id') }}</dd></div>
            <div><dt>{{ presentation.statusLabel }}</dt><dd>{{ statusLabel(valueFor(detailRecord, 'status')) }}</dd></div>
            <div><dt>{{ presentation.updatedAtLabel }}</dt><dd>{{ valueFor(detailRecord, 'updatedAt') }}</dd></div>
          </dl>
          <p v-if="spec.bindings.errorMessage" class="note"
            :class="{ 'ticket-reason-prominent': spec.presentation?.reasonEmphasis === 'prominent' }"><strong>{{ presentation.reasonLabel }}</strong><br>{{ valueFor(detailRecord, 'errorMessage') || presentation.noReason }}</p>
        </template>
        <p v-else class="hint">暂无可查看的{{ presentation.singular }}。</p>
      </component>
    </div>
  </section>
</template>

<style scoped>
.external-preview { border:1px solid var(--line); border-radius:10px; padding:16px; background:#fff; overflow-wrap:anywhere }
h2,h3 { margin:0 0 6px } h2 { font-size:21px } h3 { font-size:16px }
.hint,.empty { margin:0; color:#52645a; font-size:13px }
.filters { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr)); gap:8px; margin-top:12px }
input,select { width:100%; min-width:0; padding:8px; border:1px solid #b8c9bf; border-radius:6px; background:#fff; color:var(--ink); font:inherit; font-size:13px }
.split { display:grid; grid-template-columns:minmax(0,1.15fr) minmax(0,1fr); align-items:start; gap:10px; margin-top:12px }
.split.compact { grid-template-columns:minmax(0,1fr) }
.record-list,.detail { border:1px solid var(--line); border-radius:8px }
.record-list h3,.empty { padding:10px 12px; margin:0 }
.record { display:flex; align-items:center; justify-content:space-between; gap:8px; width:100%; text-align:left; border:0; border-top:1px solid var(--line); padding:10px 12px; background:#fff; color:var(--ink); font:inherit; font-size:13px; cursor:pointer; overflow-wrap:anywhere }
.ticket-density-compact .record { min-height:44px; padding:4px 6px; gap:6px }
.record:focus-visible { outline-offset:-2px }
.record[aria-pressed=true] { background:var(--mint); box-shadow:inset 3px 0 var(--green) }
.record small { display:block; color:#52645a }
.badge { max-width:45%; padding:3px 7px; border-radius:8px; background:var(--mint); color:var(--deep); font-size:12px }
.pager { display:flex; align-items:center; flex-wrap:wrap; gap:6px; padding:9px 12px; border-top:1px solid var(--line); color:#52645a; font-size:12px }
.pager span { margin-right:auto }
.pager button,.close { padding:4px 8px; border:1px solid var(--line); border-radius:6px; background:#fff; color:var(--deep); font:inherit; cursor:pointer }
.pager button:disabled { opacity:.5; cursor:not-allowed }
.detail { padding:12px; background:var(--wash); color:var(--ink) }
.detail dl { margin:0; font-size:13px }
.detail dl div { display:grid; grid-template-columns:minmax(68px,1fr) minmax(0,2fr); gap:8px; padding:4px 0 }
.detail dt { color:#52645a } .detail dd { margin:0 }
.note { margin:8px 0 0; padding:8px; background:#fff; border:1px solid var(--line); border-radius:6px; font-size:13px }
.note.ticket-reason-prominent { border-inline-start:4px solid #197653; background:#e6f4ed; color:#173c30; font-weight:650 }
dialog.detail { position:fixed; inset:auto 12px 12px; width:auto; max-height:70vh; margin:0 }
dialog::backdrop { background:#10251e40 } .close { float:right }
</style>
