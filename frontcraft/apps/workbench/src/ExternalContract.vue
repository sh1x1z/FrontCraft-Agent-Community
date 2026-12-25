<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef } from 'vue'
import ExternalPreview, { type ExternalPageSpec } from './ExternalPreview.vue'
import TicketAttributesPanel from './TicketAttributes.vue'
import TicketApproval from './TicketApproval.vue'
import { compareVersions, copyLabels, designerInstruction, displayChoices, ticketAttributes, type TicketAttributes } from './ticketDesigner'
import { buildTicketCopyDraft, currentCopyField, pendingCopy, resolveCopyReference, type PendingCopy } from './ticketCopyDraft'
import { recoveryFor, type RecoveryHint } from './errorRecovery'
import sampleDocument from '../../../examples/inspections/inspections.openapi.json'
import sampleMapping from '../../../examples/inspections/page-mapping.json'
import sampleRecords from '../../../examples/inspections/inspections.json'
import ticketDocument from '../../../examples/tickets/tickets.openapi.json'
import ticketMapping from '../../../examples/tickets/page-mapping.json'

export type TicketModelStatus = {
  available: boolean; provider: string | null; model: string | null; maxCalls: number
  budgetMicroCny: number; requiresApproval: boolean; hasUnsettledRequest: boolean
  scope: string[]; reservedMicroCny: number; terminalConfirmationConfigured: boolean
}
const props = defineProps<{ ticketExample?: boolean; ticketStatus?: TicketModelStatus }>()

const callConditions = computed(() => {
  if (!props.ticketExample && !recovered.value) return
  const status = props.ticketStatus
  if (status?.available !== true || status.requiresApproval !== true || status.hasUnsettledRequest !== false
      || typeof status.model !== 'string' || !status.model.trim()
      || !Number.isInteger(status.maxCalls) || status.maxCalls < 1
      || !Number.isInteger(status.budgetMicroCny) || status.budgetMicroCny < 1) return
  const provider = status.provider === 'bailian' ? '阿里云百炼'
    : status.provider === 'deepseek' && status.model === 'deepseek-flash' ? 'DeepSeek' : null
  if (!provider) return
  return { provider, model: status.model, maxCalls: status.maxCalls, budget: (status.budgetMicroCny / 1e6).toFixed(6) }
})

type JsonObject = Record<string, unknown>
type Unresolved = { path: string; message: string; suggestion: string; statusValues?: string[] }
type Mapping = {
  page: Record<string, string>
  list_operation: string; detail_operation: string; records_path: string[]; total_path: string[]
  pagination: { page: string; size: string }; fields: Record<string, string>
  filters: { field: string; parameter: string }[]
  status_labels?: Record<string, string>; status_options?: { value: string | number; label: string }[]
}
type Contract = { id: string; mapping: Mapping }
type ImportPayload = { document: JsonObject; mapping: JsonObject }
type TicketBuild = { result: 'passed' | 'failed' | 'blocked'; summary: string }
type PageSpecCheck = {
  id: string; versionId: string; sourceHash: string; suiteVersion: string
  result: 'passed' | 'failed' | 'blocked'; stage: string; summary?: string
  build: TicketBuild & { projectHash?: string }; browser: (TicketBuild & { projectHash?: string }) | null
}
export type SavedPageSpec = { fromLiveProposal?: boolean; id: string; runId: string | null; sourceHash: string; spec: ExternalPageSpec }
const historyUnavailable = ref(false)
type CopyReview = { baseRevisionId: string; confirmation: string; mode?: string }
type ChangeReview = { risk: 'low' | 'medium' | 'high'; labels: string[]; summary: string; changeCount: number }
type CopyProposal = { status: 'ready' | 'clarification_required' | 'rejected'; spec: ExternalPageSpec | null; question: string | null; changes: CopyChange[]; changeReview: ChangeReview | null; review: CopyReview | null }
type CopyChange = { field: 'title' | 'description' | 'reasonLabel' | 'listDensity' | 'reasonEmphasis'; label: string; before: string; after: string }
type ModelPreview = { id: string; baseId: string | null; expiresAt: number; reservedMicroCny: number; payload: JsonObject }
export type ModelProposal = CopyProposal & { requestId: string; usage: { inputTokens: number; outputTokens: number } }
const attributeDraft = ref<TicketAttributes>()
const attributeError = ref('')
const instruction = ref('')
const pendingField = shallowRef<PendingCopy>()
let pendingTimer: number | undefined
let proposedRequirement = ''
const assistField = ref('')
const assistValue = ref('')
const assistError = ref('')
const proposal = shallowRef<CopyProposal>()
const proposalError = ref('')
const simulateModel = ref(false)
const choices = computed(() => simulateModel.value ? [] : displayChoices(instruction.value))
const modelPreview = shallowRef<ModelPreview>()
const modelResult = shallowRef<ModelProposal>()
const livePending = ref(false)
const liveCandidate = shallowRef<ExternalPageSpec>()
function setLiveCandidate(candidate?: ExternalPageSpec) {
  showingProposal.value = false
  liveCandidate.value = candidate
}
const reviewingModel = computed(() => Boolean(livePending.value || liveCandidate.value || modelPreview.value || modelResult.value?.status === 'ready'))
const savedVersions = shallowRef<SavedPageSpec[]>([])
const historyId = ref('')
const deliveryVersion = computed(() => savedVersions.value.find(item => item.id === delivery.value?.pageSpecVersionId))
const historicalVersion = computed(() => savedVersions.value.find(item => item.id === historyId.value))
const previewVersion = computed(() => savedVersions.value.findIndex(item => item.id === delivery.value?.pageSpecVersionId) + 1)

function clearPendingField() {
  window.clearTimeout(pendingTimer)
  pendingField.value = undefined
}

function discardProposal() {
  clearPendingField()
  clearCopyReview()
}

function clearCopyReview() {
  showingProposal.value = false
  attributeDraft.value = undefined
  attributeError.value = ''
  proposedRequirement = ''
  proposal.value = undefined
  proposalError.value = ''
  modelPreview.value = undefined
  modelResult.value = undefined
  assistField.value = ''
  assistValue.value = ''
  assistError.value = ''
}

function fillCopyDraft() {
  try {
    instruction.value = buildTicketCopyDraft(assistField.value, assistValue.value)
    discardProposal()
  } catch (error) {
    assistError.value = error instanceof Error ? error.message : '文案无效。'
  }
}

type TicketDelivery = {
  buildEnabled: boolean; build: TicketBuild | null; spec: ExternalPageSpec
  pageSpecCheck?: PageSpecCheck; pageSpecVersionId?: string
}
type Run = {
  id: string; projectId: string; status: string
  pendingDecision: { id: string; version: number } | null
  activeRevision: { id: string; layout: string; spec: ExternalPageSpec } | null
  ticketDelivery?: TicketDelivery
}
const presentation = {
  id: 'external-contract', title: '外部契约预览', eyebrow: '外部契约', description: '按已确认的映射查看 B 布局。',
  singular: '记录', plural: '记录', nameLabel: '名称', updatedAtLabel: '更新时间', statusLabel: '状态', idLabel: '记录 ID',
  reasonLabel: '备注', detailEyebrow: '记录详情', searchPlaceholder: '搜索名称…', searchAction: '查询',
  allStatuses: '全部状态', operationLabel: '操作', noReason: '暂无备注',
}
const recentTicketKey = 'frontcraft-recent-ticket-run'
const handoffKey = 'frontcraft-ticket-handoff'
type Handoff = { runId: string; versionId: string; sourceHash: string }
const handoff = shallowRef<Handoff>()
const handoffError = ref('')

function prepareHandoff() {
  const target = delivery.value
  const version = savedVersions.value.find(item => item.id === target?.pageSpecVersionId)
  if (!target || !version || version.runId !== target.runId || busy.value || reviewingModel.value) return
  const reference = { runId: target.runId, versionId: version.id, sourceHash: version.sourceHash }
  try {
    localStorage.setItem(handoffKey, JSON.stringify(reference))
    handoff.value = reference
    handoffError.value = ''
  } catch {
    handoffError.value = '无法保存本地交接引用，未完成交接。'
  }
}
const maxJsonBytes = 4 * 1024 * 1024
const documentFile = shallowRef<File>()
const mappingFile = shallowRef<File>()
const payload = shallowRef<ImportPayload>()
const accepted = shallowRef<Contract>()
const preview = shallowRef<ExternalPageSpec>()
const historyComparison = computed(() => preview.value && historicalVersion.value
  ? compareVersions(preview.value, historicalVersion.value.spec) : [])
const showingProposal = ref(false)
const previewSpec = computed(() => {
  const base = preview.value
  const candidate = liveCandidate.value ?? (proposal.value?.status === 'ready' && proposal.value.spec)
  if (!base || !showingProposal.value || !candidate) return base
  // The preview keeps its confirmed bindings and data source, including on reset to defaults.
  const { title, description, reasonLabel } = candidate.page
  return { ...base, page: { ...base.page, title, description, reasonLabel }, presentation: candidate.presentation }
})
const previewHeading = ref<HTMLElement>()
const compareButton = ref<HTMLButtonElement>()

async function inspectProposal() {
  showingProposal.value = true
  await nextTick()
  compareButton.value?.focus({ preventScroll: true })
  compareButton.value?.scrollIntoView({ block: 'start' })
}
const busy = ref<'validate' | 'generate' | 'build' | 'propose' | 'confirm' | 'restore-version' | 'page-spec-check' | 'export' | 'restore' | null>(null)
const recentTicket = ref<string | null>(null)
const hideRecovery = ref(false)
const recovered = ref(false)
const retryRecovery = ref(false)
const firstFile = ref<HTMLInputElement>()
const restoreButton = ref<HTMLButtonElement>()
let restoreRequest: AbortController | undefined
const delivery = ref<(TicketDelivery & { runId: string; revisionId: string })>()
const versionDownloadReady = computed(() => {
  const report = delivery.value?.pageSpecCheck
  const version = savedVersions.value.find(item => item.id === delivery.value?.pageSpecVersionId)
  return version && report && report.versionId === version.id && report.sourceHash === version.sourceHash
    && report.suiteVersion === 'ticket-page-spec-v2' && report.result === 'passed' && report.stage === 'done'
    && report.build.result === 'passed' && report.browser?.result === 'passed'
    && Boolean(report.build.projectHash) && report.browser.projectHash === report.build.projectHash
})
const designStatus = computed(() => {
  if (busy.value === 'confirm') return '正在保存版本…'
  if (busy.value === 'propose') return '正在处理提案…'
  if (busy.value === 'restore-version') return '正在恢复版本…'
  if (busy.value === 'page-spec-check') return '正在验收…'
  if (livePending.value) return '正在等待真实模型确认或结果'
  if (liveCandidate.value) return '真实提案 · 待审阅'
  if (proposalError.value) return '提案处理失败'
  if (modelPreview.value) return '等待确认模拟'
  if (proposal.value?.status === 'ready') return '待审阅 · ' + proposal.value.changes.length + ' 项修改'
  if (proposal.value?.status === 'clarification_required') return '需要补充需求'
  if (proposal.value?.status === 'rejected') return '需求超出范围'
  if (attributeDraft.value || instruction.value.trim()) return '草稿 · 尚未生成提案'
  if (versionDownloadReady.value) return '验收通过 · 可下载'
  if (delivery.value?.pageSpecCheck) return '验收未通过'
  return previewVersion.value ? 'V' + previewVersion.value + ' · 已保存，待验收' : '固定模板 · 可编辑'
})
let mounted = true
syncRecentTicket()
window.addEventListener('storage', syncRecentTicket)
onUnmounted(() => {
  mounted = false
  clearPendingField()
  restoreRequest?.abort()
  window.removeEventListener('storage', syncRecentTicket)
})
const message = ref('')
const unresolved = ref<Unresolved[]>([])
const labels = ref<{ code: string; label: string }[]>([])
const pageCopyPatch = ref({ title: '', description: '', reasonLabel: '' })
const mappingDraft = ref('')
let projectId: string | undefined

class ApiError extends Error {
  readonly recovery?: RecoveryHint
  constructor(message: string, readonly unresolved: Unresolved[], readonly status: number, code?: string) {
    const recovery = recoveryFor(code)
    super(recovery ? `${message} · ${recovery.label}` : message)
    this.recovery = recovery
  }
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  const data = await response.json() as T & { error?: { code?: string; message?: string }; unresolved?: Unresolved[] }
  if (!response.ok) throw new ApiError(data.error?.message ?? `HTTP ${response.status}`,
    data.error?.code === 'unresolved_mapping' ? data.unresolved ?? [] : [], response.status,
    data.error?.code)
  return data
}

function isObject(value: unknown): value is JsonObject {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

async function readObject(file: File, name: string): Promise<JsonObject> {
  if (file.size > maxJsonBytes) throw new Error(`${name} 不能超过 4 MiB。`)
  let value: unknown
  try { value = JSON.parse(await file.text()) }
  catch { throw new Error(`无法读取 ${name}：请选择有效的 JSON 文件。`) }
  if (!isObject(value)) throw new Error(`${name} 的顶层必须是 JSON 对象。`)
  return value
}

function sameJson(left: unknown, right: unknown): boolean {
  if (left === right) return true
  if (Array.isArray(left) && Array.isArray(right)) {
    return left.length === right.length && left.every((item, index) => sameJson(item, right[index]))
  }
  return isObject(left) && isObject(right) && Object.keys(left).length === Object.keys(right).length
    && Object.entries(left).every(([key, value]) => Object.hasOwn(right, key) && sameJson(value, right[key]))
}

const useSample = computed(() => {
  const spec = preview.value
  return spec && sameJson(payload.value?.document, sampleDocument)
    && spec.source.listOperation === sampleMapping.list_operation
    && spec.source.detailOperation === sampleMapping.detail_operation && sameJson(spec.bindings, sampleMapping.fields)
    && spec.pagination.recordsPath === sampleMapping.records_path.join('.')
    && spec.pagination.totalPath === sampleMapping.total_path.join('.')
})
const boundRecords = computed(() => useSample.value ? sampleRecords : [])
const readyToRetry = computed(() => labels.value.length > 0 && labels.value.every(item => item.label.trim()))
const summary = computed(() => {
  const mapping = accepted.value?.mapping
  if (!mapping) return []
  const fields = { id: '标识', name: '名称', status: '状态', updatedAt: '更新时间', errorMessage: '备注' }
  return [
    { title: '接口', entries: [['列表', mapping.list_operation], ['详情', mapping.detail_operation]] },
    { title: '数据与分页', entries: [['记录路径', mapping.records_path.join('.')], ['总数路径', mapping.total_path.join('.')],
      ['页码参数', mapping.pagination.page], ['每页条数', mapping.pagination.size]] },
    { title: '记录字段', entries: Object.entries(fields).flatMap(([field, title]) => mapping.fields[field] ? [[title, mapping.fields[field]]] : []) },
    { title: '筛选参数', entries: mapping.filters.map(({field, parameter}) => [field, parameter]) },
  ]
})
const statusEntries = computed(() => {
  const mapping = accepted.value?.mapping
  return mapping?.status_options?.map(({value, label}) => [String(value), label]) ?? Object.entries(mapping?.status_labels ?? {})
})

function syncRecentTicket() {
  recentTicket.value = localStorage.getItem(recentTicketKey)
  handoff.value = undefined
  handoffError.value = ''
  const stored = localStorage.getItem(handoffKey)
  if (!stored) return
  try {
    const record = JSON.parse(stored)
    if (['runId', 'versionId', 'sourceHash'].every(key => typeof record?.[key] === 'string' && record[key])) {
      handoff.value = record
      return
    }
  } catch {
    handoffError.value = '本地交接引用已损坏，请重新准备隔离交付。'
    return
  }
  handoffError.value = '本地交接引用不完整，请重新准备隔离交付。'
}

function clearPreview() {
  liveCandidate.value = undefined
  livePending.value = false
  instruction.value = ''
  simulateModel.value = false
  savedVersions.value = []
  discardProposal()
  preview.value = undefined
  delivery.value = undefined
  recovered.value = false
}

async function returnToImport() {
  const wasRecovered = recovered.value
  clearPreview()
  if (!wasRecovered) return
  hideRecovery.value = false
  message.value = ''
  await nextTick()
  const target = restoreButton.value ?? firstFile.value
  target?.focus()
}

function startNewImport() {
  restoreRequest?.abort()
  restoreRequest = undefined
  if (busy.value === 'restore') busy.value = null
  hideRecovery.value = true
  retryRecovery.value = false
  message.value = ''
  firstFile.value?.focus()
}

async function showPreview(run: Run, isRecovery = false, expected?: Handoff) {
  const active = run.activeRevision
  if (run.status !== 'succeeded' || active?.layout !== 'split') throw new Error('未生成可用的 B 分栏版本。')
  historyUnavailable.value = false
  if (run.ticketDelivery) {
    const signal = restoreRequest?.signal
    try {
      const response = await fetch(`/api/projects/${run.projectId}/page-specs`, { cache: 'no-store', signal })
      if (!response.ok) throw new Error('无法读取已确认版本。')
      const versions = await response.json() as SavedPageSpec[]
      if (!mounted || signal?.aborted) return
      savedVersions.value = versions.filter(version => version.runId === run.id)
    } catch {
      if (!mounted || signal?.aborted) return
      historyUnavailable.value = true
      savedVersions.value = []
    }
  }
  if (expected) {
    const latest = savedVersions.value.at(-1)
    if (historyUnavailable.value || expected.runId !== run.id || latest?.id !== expected.versionId
        || latest.sourceHash !== expected.sourceHash || localStorage.getItem(handoffKey) !== JSON.stringify(expected)) {
      savedVersions.value = []
      handoffError.value = '交接版本不匹配或版本历史不可用，已阻止恢复。请核对最新版本并重新交接。'
      return
    }
  }
  projectId = run.projectId
  pageCopyPatch.value = { title: '', description: '', reasonLabel: '' }
  delivery.value = run.ticketDelivery && { ...run.ticketDelivery, spec: active.spec, runId: run.id, revisionId: active.id }
  recovered.value = isRecovery
  preview.value = active.spec
  const latest = savedVersions.value.at(-1)
  if (latest && delivery.value) selectVersion(delivery.value, latest)
  await nextTick()
  previewHeading.value?.focus()
}

async function forgetUnavailable(runId: string) {
  if (localStorage.getItem(recentTicketKey) === runId) localStorage.removeItem(recentTicketKey)
  syncRecentTicket()
  clearPreview()
  retryRecovery.value = false
  message.value = '原任务无法继续，请重新导入。'
  await nextTick()
  firstFile.value?.focus()
}

async function restoreTicket(expected?: Handoff) {
  if (busy.value) return
  syncRecentTicket()
  const runId = expected?.runId ?? recentTicket.value
  if (!runId) {
    await nextTick()
    firstFile.value?.focus()
    return
  }
  const request = new AbortController()
  restoreRequest = request
  busy.value = 'restore'
  message.value = ''
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(runId)}`, { cache: 'no-store', signal: request.signal })
    if (response.status === 404) {
      if (!request.signal.aborted) await forgetUnavailable(runId)
      return
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const run = await response.json() as Run
    if (request.signal.aborted) return
    if (run.id !== runId || typeof run.status !== 'string' || !Object.hasOwn(run, 'activeRevision')) {
      throw new Error('任务快照不完整。')
    }
    if (run.status !== 'succeeded' || run.activeRevision?.layout !== 'split' || !run.ticketDelivery) {
      await forgetUnavailable(runId)
      return
    }
    retryRecovery.value = false
    await showPreview(run, true, expected)
  } catch {
    if (request.signal.aborted) return
    retryRecovery.value = true
    message.value = '暂时无法读取交付状态。恢复记录已保留，请重试。'
  } finally {
    if (restoreRequest === request) {
      restoreRequest = undefined
      busy.value = null
    }
  }
}

function selectFile(event: Event, kind: 'document' | 'mapping') {
  if (busy.value === 'restore') startNewImport()
  hideRecovery.value = true
  const file = (event.target as HTMLInputElement).files?.[0]
  if (kind === 'document') documentFile.value = file
  else mappingFile.value = file
  projectId = undefined
  payload.value = undefined
  accepted.value = undefined
  clearPreview()
  labels.value = []
  unresolved.value = []
  message.value = ''
}

onMounted(() => {
  if (!props.ticketExample) return
  hideRecovery.value = true
  documentFile.value = new File([JSON.stringify(ticketDocument)], 'tickets.openapi.json')
  mappingFile.value = new File([JSON.stringify(ticketMapping)], 'page-mapping.json')
  void validate()
})

async function validate(repair = false) {
  if (busy.value || !documentFile.value || !mappingFile.value
      || (repair && labels.value.length > 0 && !readyToRetry.value)) return
  busy.value = 'validate'
  message.value = ''
  unresolved.value = []
  accepted.value = undefined
  clearPreview()
  try {
    if (repair && payload.value) {
      if (labels.value.length > 0) {
        payload.value = { ...payload.value, mapping: { ...payload.value.mapping,
          status_labels: Object.fromEntries(labels.value.map(({code, label}) => [code, label.trim()])) } }
      } else {
        let mapping: unknown
        try { mapping = JSON.parse(mappingDraft.value) }
        catch { throw new Error('映射 JSON 格式无效，请修正后重试。') }
        if (!isObject(mapping)) throw new Error('映射 JSON 顶层必须是对象。')
        payload.value = { ...payload.value, mapping }
      }
    } else {
      labels.value = []
      const document = await readObject(documentFile.value, 'OpenAPI JSON')
      const mapping = await readObject(mappingFile.value, '映射 JSON')
      if (mapping.page === undefined || isObject(mapping.page)) mapping.page = { ...presentation, ...mapping.page }
      mappingDraft.value = JSON.stringify(mapping, null, 2)
      payload.value = { document, mapping }
    }
    if (new TextEncoder().encode(JSON.stringify(payload.value)).length > maxJsonBytes) {
      throw new Error('契约与映射合并后不能超过 4 MiB。')
    }
    if (!projectId) projectId = (await post<{ id: string }>('/projects', { name: '外部契约预览' })).id
    accepted.value = await post<Contract>(`/projects/${projectId}/contracts`, payload.value)
    labels.value = []
  } catch (error) {
    message.value = error instanceof Error ? error.message : '契约校验失败。'
    if (error instanceof ApiError) {
      unresolved.value = error.unresolved
      const statusIssue = error.unresolved.find(issue => issue.path === '#/mapping/status_labels')
      const existing = payload.value?.mapping.status_labels
      labels.value = (statusIssue?.statusValues ?? []).map(code => ({
        code, label: isObject(existing) && Object.hasOwn(existing, code) && typeof existing[code] === 'string' ? existing[code] : '',
      }))
    }
  } finally {
    busy.value = null
  }
}

async function generate() {
  const contract = accepted.value
  if (!contract || !projectId || busy.value) return
  busy.value = 'generate'
  message.value = ''
  try {
    let run = await post<Run>(`/projects/${projectId}/runs`, {
      contractId: contract.id, requirement: '根据已确认的外部契约生成 B 列表分栏', requestKey: `external-${contract.id}`, mode: 'fixed',
    })
    if (run.pendingDecision) {
      run = await post<Run>(`/runs/${run.id}/decisions`, {
        decisionId: run.pendingDecision.id, version: run.pendingDecision.version, choice: 'B',
      })
    }
    if (!mounted) return
    await showPreview(run)
    if (mounted && run.ticketDelivery) {
      localStorage.setItem(recentTicketKey, run.id)
      syncRecentTicket()
    }
  } catch (error) {
    message.value = error instanceof Error ? error.message : 'B 预览生成失败。'
  } finally {
    busy.value = null
  }
}

function editAttributes(draft: TicketAttributes) {
  discardProposal()
  attributeDraft.value = draft
}

function fillDisplayDraft(choice: string) {
  if (busy.value || !choices.value.includes(choice)) return
  discardProposal()
  instruction.value = choice
}

function proposeAttributes() {
  if (!preview.value || !attributeDraft.value || busy.value || simulateModel.value) {
    attributeError.value = '请先修改页面属性。'
    return
  }
  try {
    const requirement = designerInstruction(preview.value, attributeDraft.value)
    if (!requirement) {
      attributeError.value = '属性与当前版本相同，请先修改。'
      return
    }
    instruction.value = requirement
    void proposeCopy()
  } catch (error) {
    attributeError.value = error instanceof Error ? error.message : '请核对属性。'
  }
}

async function proposeCopy() {
  const target = delivery.value
  if (!target || busy.value || reviewingModel.value || !instruction.value.trim()) return
  busy.value = 'propose'
  const requirement = simulateModel.value ? instruction.value
    : resolveCopyReference(instruction.value, currentCopyField(pendingField.value, target, Date.now()))
  // Consume before the request: a failed submission must not carry context into a retry.
  discardProposal()
  message.value = ''
  try {
    const request = { requirement, baseId: target.pageSpecVersionId }
    if (simulateModel.value) {
      modelPreview.value = await post<ModelPreview>(`/runs/${target.runId}/ticket-model/preview`, request)
    } else {
      proposal.value = await post<CopyProposal>(`/runs/${target.runId}/page-spec-proposal`, request)
      if (proposal.value.status === 'ready') proposedRequirement = requirement
      if (mounted && proposal.value.status === 'clarification_required') {
        const pending = pendingCopy(requirement, target, Date.now())
        if (pending) {
          pendingField.value = pending
          pendingTimer = window.setTimeout(clearPendingField, pending.expiresAt - Date.now())
        }
      }
    }
  } catch (error) {
    proposalError.value = error instanceof ApiError ? error.message : '请检查本地服务后重试。'
  } finally {
    busy.value = null
  }
}

async function dismissModelRequest() {
  const target = delivery.value
  const requestId = modelPreview.value?.id ?? modelResult.value?.requestId
  if (!target || !requestId || busy.value) return
  busy.value = 'propose'
  try {
    await post(`/runs/${target.runId}/ticket-model/dismiss`, {requestId})
    discardProposal()
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) discardProposal()
    else proposalError.value = error instanceof ApiError ? error.message : '无法取消请求，请检查本地服务。'
  } finally {
    busy.value = null
  }
}

async function submitModelRequest() {
  const target = delivery.value
  const pending = modelPreview.value
  if (!target || !pending || busy.value) return
  busy.value = 'propose'
  discardProposal()
  try {
    const result = await post<ModelProposal>(`/runs/${target.runId}/ticket-model/submit`, {requestId: pending.id})
    modelResult.value = result
    proposal.value = result
  } catch (error) {
    proposalError.value = error instanceof ApiError ? error.message : '未收到模拟执行结果。此请求不会自动重试。'
  } finally {
    busy.value = null
  }
}

function selectVersion(target: NonNullable<typeof delivery.value>, version: SavedPageSpec) {
  discardProposal()
  instruction.value = ''
  historyId.value = ''
  pageCopyPatch.value = { title: '', description: '', reasonLabel: '' }
  target.pageSpecCheck = undefined
  target.pageSpecVersionId = version.id
  target.spec = version.spec
  preview.value = version.spec
  if (!savedVersions.value.some(item => item.id === version.id)) {
    savedVersions.value = [...savedVersions.value, version]
  }
}

async function restoreVersion() {
  const target = delivery.value
  const historical = historicalVersion.value
  if (!target || !historical || !projectId || busy.value || reviewingModel.value) return
  busy.value = 'restore-version'
  message.value = ''
  try {
    const restored = await post<SavedPageSpec>(`/page-specs/${historical.id}/restore`, { projectId })
    selectVersion(target, restored)
  } catch (error) {
    message.value = error instanceof Error ? error.message : '版本恢复失败。'
  } finally {
    busy.value = null
  }
}

async function confirmCopy() {
  const target = delivery.value
  const candidate = proposal.value
  if (!target || busy.value || candidate?.status !== 'ready' || !candidate.spec) return
  if (!candidate.review) return
  busy.value = 'confirm'
  proposalError.value = ''
  try {
    const version = modelResult.value
      ? await post<SavedPageSpec>(`/runs/${target.runId}/ticket-model/confirm`, {
          requestId: modelResult.value.requestId, review: candidate.review,
        })
      : await post<SavedPageSpec>(`/runs/${target.runId}/page-spec-proposal/confirm`, {
          requirement: proposedRequirement, spec: candidate.spec, baseId: target.pageSpecVersionId, review: candidate.review,
        })
    selectVersion(target, version)
  } catch (error) {
    proposalError.value = error instanceof ApiError ? error.message : '确认失败，请重试。'
  } finally {
    busy.value = null
  }
}

async function runPageSpecGate(target: NonNullable<typeof delivery.value>, version: SavedPageSpec) {
  if (target.pageSpecVersionId !== version.id) selectVersion(target, version)
  target.pageSpecCheck = await post<PageSpecCheck>(`/page-specs/${version.id}/check`, {})
}

async function checkPageSpec() {
  const target = delivery.value
  if (!target || !projectId || busy.value || reviewingModel.value) return
  busy.value = 'page-spec-check'
  target.pageSpecCheck = undefined
  message.value = ''
  try {
    const selected = savedVersions.value.find(version => version.id === target.pageSpecVersionId)
    const version = selected ?? await post<SavedPageSpec>(`/projects/${projectId}/page-specs`, {
      requirement: '用户确认当前合成工单 B 页面规格', spec: target.spec,
    })
    await runPageSpecGate(target, version)
  } catch (error) {
    message.value = error instanceof Error ? error.message : 'PageSpec 门禁失败。'
  } finally {
    busy.value = null
  }
}

async function revisePageSpecCopy() {
  const target = delivery.value
  if (!target?.pageSpecVersionId || !projectId || busy.value || reviewingModel.value) return
  const patch = Object.fromEntries(Object.entries(pageCopyPatch.value)
    .map(([key, value]) => [key, value.trim()]).filter(([, value]) => value))
  if (!Object.keys(patch).length) return
  busy.value = 'page-spec-check'
  target.pageSpecCheck = undefined
  message.value = ''
  try {
    const version = await post<SavedPageSpec>(`/page-specs/${target.pageSpecVersionId}/revisions`, {
      projectId, patch,
    })
    pageCopyPatch.value = { title: '', description: '', reasonLabel: '' }
    await runPageSpecGate(target, version)
  } catch (error) {
    message.value = error instanceof Error ? error.message : 'PageSpec 文案修正失败。'
  } finally {
    busy.value = null
  }
}

async function buildTicket() {
  const target = delivery.value
  if (!target?.buildEnabled || busy.value) return
  busy.value = 'build'
  target.build = null
  message.value = ''
  try {
    target.build = await post<TicketBuild>(`/revisions/${target.revisionId}/ticket-build`, {})
  } catch (error) {
    message.value = error instanceof Error ? error.message : '工单构建失败。'
  } finally {
    busy.value = null
  }
}

async function downloadTicket(confirmed = false) {
  const target = delivery.value
  if (!target || busy.value || (confirmed ? !versionDownloadReady.value : target.build?.result !== 'passed')) return
  const endpoint = confirmed ? `page-specs/${target.pageSpecVersionId}/export` : `runs/${target.runId}/ticket-export`
  const body = confirmed ? { runId: target.runId, checkId: target.pageSpecCheck?.id } : {}
  busy.value = 'export'
  message.value = ''
  try {
    const response = await fetch(`/api/${endpoint}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
    if (!response.ok) {
      const error = await response.json() as { error?: { message?: string } }
      if (response.status === 409) {
        if (confirmed) target.pageSpecCheck = undefined
        else target.build = null
      }
      throw new Error(error.error?.message ?? `HTTP ${response.status}`)
    }
    const archive = await response.blob()
    if (!mounted) return
    const url = URL.createObjectURL(archive)
    const link = document.createElement('a')
    link.href = url
    link.download = confirmed ? `frontcraft-tickets-${target.pageSpecVersionId}-b-split.zip` : 'frontcraft-tickets-b-split.zip'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 0)
  } catch (error) {
    message.value = error instanceof Error ? error.message : 'ZIP 下载失败。'
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <section class="request-card external-contract" aria-labelledby="external-title">
    <p class="eyebrow">契约来源 · {{ ticketExample ? '合成示例' : '本地文件' }}</p>
    <h1 id="external-title">{{ ticketExample ? '工单管理示例' : '外部契约导入' }}</h1>
    <p v-if="ticketExample" class="hint">已载入合成工单契约和映射。默认离线；生成 B 预览不调用模型。真实模式须另行审批并逐次终端确认。</p>
    <p v-else class="hint">选择 OpenAPI 和页面映射文件，核对后生成固定 B 预览。校验通过的契约与映射会保存到本地任务服务；不会访问业务接口或调用模型。</p>
    <p v-if="handoffError" role="alert" class="error">{{ handoffError }}</p>
    <section v-if="handoff && !ticketExample && !hideRecovery && !preview" class="binding-card ticket-delivery">
      <h2>已指定的工单交接版本</h2>
      <p>{{ handoff.versionId }} · 与最近任务分开，按任务、版本和内容摘要核对。</p>
      <button type="button" class="primary" :disabled="Boolean(busy)" @click="restoreTicket(handoff)">恢复交接版本</button>
    </section>
    <section v-if="recentTicket && !hideRecovery && !preview" class="binding-card ticket-delivery" aria-labelledby="recent-ticket-title">
      <h2 id="recent-ticket-title">最近一次合成工单交付</h2>
      <p class="hint">恢复后按本地服务的最新记录显示，不会自动构建或下载。</p>
      <p v-if="busy === 'restore'" class="ticket-status" role="status">正在读取交付状态…</p>
      <div class="delivery-actions">
        <button ref="restoreButton" type="button" class="primary" :disabled="Boolean(busy)" @click="restoreTicket()">
          {{ retryRecovery ? '重试恢复' : '恢复交付' }}
        </button>
        <button type="button" class="back reimport" @click="startNewImport">重新导入</button>
      </div>
    </section>
    <button v-if="ticketExample && !accepted" type="button" class="primary" :disabled="Boolean(busy)" @click="validate()">{{ busy ? '正在校验…' : '重试校验' }}</button>
    <form v-show="!recovered && !ticketExample" class="source-form" @submit.prevent="validate()">
      <div class="file-pair">
        <label><span>OpenAPI JSON</span><input ref="firstFile" type="file" accept=".json,application/json" :disabled="Boolean(busy && busy !== 'restore')" @change="selectFile($event, 'document')"></label>
        <label><span>映射 JSON</span><input type="file" accept=".json,application/json" :disabled="Boolean(busy && busy !== 'restore')" @change="selectFile($event, 'mapping')"></label>
      </div>
      <button type="submit" class="primary" :disabled="!documentFile || !mappingFile || Boolean(busy)">{{ busy === 'validate' && !labels.length ? '正在校验…' : '校验映射' }}</button>
    </form>
    <div v-if="message" class="error" role="alert">
      <strong>{{ message }}</strong>
      <ul v-if="unresolved.length">
        <li v-for="item in unresolved" :key="item.path"><code>{{ item.path }}</code> · {{ item.message }}<br>{{ item.suggestion }}</li>
      </ul>
      <p v-if="unresolved.length && !labels.length">可直接编辑下方映射 JSON，保存后重新校验。</p>
    </div>
    <form v-if="labels.length" class="repair" @submit.prevent="validate(true)">
      <h2>补齐状态显示标签</h2>
      <p class="hint">这些枚举值由契约声明，请为每个值填写页面标签。</p>
      <div class="label-grid">
        <label v-for="item in labels" :key="item.code"><code>{{ item.code }}</code>
          <input v-model="item.label" required :disabled="Boolean(busy)">
        </label>
      </div>
      <button type="submit" class="primary" :disabled="!readyToRetry || Boolean(busy)">补齐并重新校验</button>
    </form>
    <form v-if="payload && !accepted && !labels.length && message" class="repair mapping-editor" @submit.prevent="validate(true)">
      <label for="mapping-editor"><strong>映射 JSON 编辑器</strong></label>
      <textarea id="mapping-editor" v-model="mappingDraft" rows="16" spellcheck="false" :disabled="Boolean(busy)"></textarea>
      <button type="submit" class="primary" :disabled="Boolean(busy)">保存并重新校验</button>
    </form>
    <section v-if="accepted && !preview" class="confirmation" aria-labelledby="external-confirmation-title">
      <h2 id="external-confirmation-title">确认映射</h2>
      <p class="hint">校验已通过。渲染前请核对以下映射。<template v-if="!ticketExample">如需调整，请更换映射文件。</template></p>
      <div class="bindings">
        <section v-for="group in summary" :key="group.title" class="binding-card">
          <h3>{{ group.title }}</h3>
          <dl v-if="group.entries.length">
            <div v-for="([label, field], index) in group.entries" :key="index"><dt>{{ label }}</dt><dd><code>{{ field }}</code></dd></div>
          </dl>
          <p v-else class="hint">未配置</p>
        </section>
        <section class="binding-card">
          <h3>状态标签</h3>
          <dl><div v-for="[code, label] in statusEntries" :key="code"><dt><code>{{ code }}</code></dt><dd>{{ label }}</dd></div></dl>
        </section>
      </div>
      <button type="button" class="primary" :disabled="Boolean(busy)" @click="generate">{{ busy === 'generate' ? '正在生成 B…' : '确认并生成 B 预览' }}</button>
    </section>
    <div v-if="preview" class="generated" ref="previewHeading" tabindex="-1">
      <button type="button" class="back" :disabled="Boolean(busy) || reviewingModel" @click="returnToImport">{{ recovered ? '返回导入' : '返回映射' }}</button>
      <div v-if="delivery && !historyUnavailable" class="design-header">
        <h2>01 · 页面设计</h2>
        <span role="status">{{ designStatus }}</span>
      </div>
      <div v-if="liveCandidate || (proposal?.status === 'ready' && proposal.spec)" class="compare-controls" role="group" aria-label="预览对比">
        <button type="button" :aria-pressed="!showingProposal" @click="showingProposal = false">查看原版</button>
        <button ref="compareButton" type="button" :aria-pressed="showingProposal" @click="showingProposal = true">查看修改效果</button>
        <span role="status">{{ showingProposal ? '提案预览 · 尚未保存，不用于交付' : '正在查看原版' }}</span>
      </div>
      <div :class="{ 'design-grid': delivery && !historyUnavailable && !simulateModel }">
        <ExternalPreview v-if="previewSpec" :spec="previewSpec" :records="boundRecords" :api-enabled="Boolean(delivery)"
          :version="showingProposal ? undefined : previewVersion" />
        <TicketAttributesPanel v-if="delivery && !historyUnavailable && !simulateModel"
          :model-value="attributeDraft ?? ticketAttributes(liveCandidate ?? proposal?.spec ?? preview)" :disabled="Boolean(busy) || livePending || Boolean(liveCandidate)" :error="attributeError"
          :editing="Boolean(attributeDraft)"
          @update:model-value="editAttributes" @propose="proposeAttributes" @reset="discardProposal" />
      </div>
      <p v-if="delivery && historyUnavailable" role="alert">版本历史暂不可用，当前仅显示原始固定模板。请刷新后恢复交付以重试。</p>
      <section v-if="delivery && !historyUnavailable" class="binding-card ticket-delivery" aria-label="离线文案提案">
        <h2>02 · 离线文案提案</h2>
        <p class="hint">可调整标题、页面说明、处理记录标签，以及列表密度和处理记录强调。文案用引号标明；例如：列表改为紧凑，突出处理记录。</p>
        <p v-if="ticketStatus?.hasUnsettledRequest" class="hint" role="status">
          真实模型已暂停调用：有未结算用量。请先核对供应商用量，不要重试。仍可使用离线规则和本地模拟。
        </p>
        <details v-else-if="callConditions" class="call-conditions hint">
          <summary>真实模型 · {{ callConditions.provider }} / {{ callConditions.model }} · 查看调用条件</summary>
          <p>服务配置不代表已连通。离线提案不计费。真实生成请先关闭模型模拟，再展开「工单模型审批」。</p>
          <p v-if="!ticketStatus?.terminalConfirmationConfigured">未配置终端确认，暂不能发起真实审批。请检查本机交互终端启动方式。</p>
          <p>真实调用需要单独审批，每次发送前还需终端确认。单份审批最多 {{ callConditions.maxCalls }} 次，本地预算上限 ¥{{ callConditions.budget }}，不代表供应商扣费上限。</p>
        </details>
        <p v-else class="hint" role="status">真实模型模式尚未启用并保持阻断。当前只有离线规则和本地模拟，不会向模型服务发送内容；真实调用与额外上下文外发须另行批准。</p>
        <p v-if="!callConditions && !ticketStatus?.hasUnsettledRequest" class="hint">
          初次使用：先在下方输入完整需求并生成离线提案。真实模式需服务端环境变量和独立交互终端，请勿在需求中输入密钥。
        </p>
        <label class="model-mode">
          <input v-model="simulateModel" type="checkbox" :disabled="Boolean(busy) || reviewingModel" @change="discardProposal">
          模型模拟（本地替身，不联网、不计费）
        </label>
        <form class="copy-request" @submit.prevent="proposeCopy">
          <label for="copy-request">文案需求</label>
          <textarea id="copy-request" v-model="instruction" :disabled="Boolean(busy) || reviewingModel" maxlength="2000" rows="2"
            placeholder="把标题改为「晨班工单」，列表紧凑一些，突出处理记录" @input="clearCopyReview"></textarea>
          <button v-if="!reviewingModel" type="submit" class="primary" :disabled="Boolean(busy) || !instruction.trim() || Boolean(attributeDraft)">
            {{ busy === 'propose' ? '正在准备…' : simulateModel ? '预览模拟请求' : '生成提案' }}
          </button>
        </form>
        <p v-if="pendingField" class="hint">
          本地待补：{{ copyLabels[pendingField.field] }}。5 分钟内下一次提案可写“那一项用「新文案」”。
          <button v-if="!proposal" type="button" @click="clearPendingField">取消指代</button>
        </p>
        <section v-if="modelPreview" class="model-preview" aria-label="模拟请求审阅">
          <h3>模拟请求审阅 · 未执行</h3>
          <p>基准：{{ modelPreview.baseId ?? '固定模板' }}；有效期至 {{ new Date(modelPreview.expiresAt * 1000).toLocaleTimeString() }}；模拟预留 {{ modelPreview.reservedMicroCny }} 微元，并非真实费用。</p>
          <details><summary>查看完整请求 JSON</summary><pre>{{ JSON.stringify(modelPreview.payload, null, 2) }}</pre></details>
          <div class="delivery-actions">
            <button type="button" class="primary" :disabled="Boolean(busy)" @click="submitModelRequest">确认执行模拟</button>
            <button type="button" class="back" :disabled="Boolean(busy)" @click="dismissModelRequest">取消模拟请求</button>
          </div>
        </section>
        <p v-if="modelResult" class="hint">模型模拟结果 · 固定测试用量：输入 {{ modelResult.usage.inputTokens }}、输出 {{ modelResult.usage.outputTokens }} token。未联网、未计费。</p>
        <table v-if="proposal?.status === 'ready' && proposal.changes.length" class="copy-review">
          <caption>待审阅 · 尚未保存</caption>
          <thead><tr><th>字段</th><th>当前值</th><th>建议值</th></tr></thead>
          <tbody>
            <tr v-for="change in proposal.changes" :key="change.field">
              <th scope="row">{{ change.label }}</th><td>{{ change.before }}</td>
              <td><strong>{{ change.after }}</strong></td>
            </tr>
          </tbody>
        </table>
        <p v-if="proposal?.changeReview" class="hint" role="status">
          变更风险：{{ proposal.changeReview.risk }} · {{ proposal.changeReview.summary }}
        </p>
        <template v-else-if="proposal?.status === 'clarification_required'">
          <p role="status">
            需要补充 · {{ proposal.question }}
            <template v-if="!pendingField && !choices.length">请在上方重填字段名和值；文案加引号，展示设置无需引号。</template>
            <template v-if="!choices.length">每项限 80 个字符，请与当前文案区分。</template>
          </p>
          <fieldset v-if="choices.length" class="copy-assist">
            <legend>选择展示设置 · 仅填入草稿</legend>
            <div class="delivery-actions">
              <button v-for="choice in choices" :key="choice" type="button" class="back"
                :disabled="Boolean(busy)" @click="fillDisplayDraft(choice)">{{ choice }}</button>
              <button type="button" class="back" :disabled="Boolean(busy)" @click="discardProposal">取消补全</button>
            </div>
          </fieldset>
          <fieldset v-else class="copy-assist">
            <legend>补全需求草稿</legend>
            <label>要修改的字段
              <select v-model="assistField" :disabled="Boolean(busy)" @change="clearPendingField">
                <option value="">请选择</option>
                <option value="title">标题</option>
                <option value="description">页面说明</option>
                <option value="reasonLabel">处理记录标签</option>
              </select>
            </label>
            <label>新文案<input v-model="assistValue" maxlength="80" :disabled="Boolean(busy)"></label>
            <p v-if="assistError" role="alert">{{ assistError }}</p>
            <div class="delivery-actions">
              <button type="button" :disabled="Boolean(busy) || !assistField || !assistValue.trim()" @click="fillCopyDraft">填入需求草稿</button>
              <button type="button" :disabled="Boolean(busy)" @click="discardProposal">取消补全</button>
            </div>
          </fieldset>
        </template>
        <p v-else-if="proposal?.status === 'rejected'" role="status">
          已拒绝 · 不支持这条指令。请按示例只修改允许的展示设置或文案，不要更改布局、操作或接口。
        </p>
        <div v-if="proposalError" role="alert" class="error"><span>提案请求失败 · {{ proposalError }}</span></div>
        <p v-if="proposal?.status === 'ready' && !simulateModel" class="hint">可在页面属性中继续调整，修改后需重新生成提案。</p>
        <button v-if="proposal?.status === 'ready' && proposal.spec" type="button" class="back"
          :disabled="Boolean(busy)" @click="inspectProposal">跳转到提案预览</button>
        <button v-if="proposal?.status === 'ready' && proposal.changes.length" class="primary" type="button"
          :disabled="Boolean(busy) || !proposal.review" @click="confirmCopy">{{ busy === 'confirm' ? '正在保存…' : '确认并保存版本' }}</button>
        <button v-if="proposal?.status === 'ready' && !modelResult" class="back" type="button"
          :disabled="Boolean(busy)" @click="discardProposal">放弃修改</button>
        <button v-if="modelResult?.status === 'ready'" class="back" type="button"
          :disabled="Boolean(busy)" @click="dismissModelRequest">放弃模拟提案</button>
        <p v-if="delivery.pageSpecVersionId" class="ticket-status" role="status">
          当前确认版本 · <code>{{ delivery.pageSpecVersionId }}</code>
        </p>
        <details v-if="savedVersions.length" class="history">
          <summary>历史版本（{{ savedVersions.length }}）</summary>
          <label>选择历史版本
            <select v-model="historyId" :disabled="Boolean(busy) || livePending || Boolean(liveCandidate) || modelResult?.status === 'ready'"
              @change="!reviewingModel && discardProposal()">
              <option value="">选择版本以对比页面属性</option>
              <option v-for="(version, index) in savedVersions" :key="version.id" :value="version.id">
                V{{ index + 1 }} · {{ version.fromLiveProposal ? '真实提案 · ' : '' }}{{ version.spec.page.title }} · {{ version.id }}
              </option>
            </select>
          </label>
          <template v-if="historicalVersion">
            <p class="history-count">当前确认版 → 所选历史版 · {{ historyComparison.filter(row => row.before !== row.after).length }} 项不同</p>
            <dl aria-label="恢复前属性对比">
              <div v-for="row in historyComparison" :key="row.label">
                <dt>{{ row.label }}</dt>
                <dd v-if="row.before !== row.after">{{ row.before }} → <strong>{{ row.after }}</strong></dd>
                <dd v-else><span>{{ row.after }}</span> · 相同</dd>
              </div>
            </dl>
            <p class="hint">恢复会新建版本，清除未确认的提案，并要求重新验收。历史记录保持不变。</p>
            <button type="button" class="back" :disabled="Boolean(busy) || reviewingModel" @click="restoreVersion">恢复为新版本</button>
          </template>
        </details>
      </section>
      <TicketApproval v-if="(ticketExample || recovered) && delivery && !historyUnavailable && callConditions && ticketStatus" :recovered="recovered"
        :key="delivery.runId" :run-id="delivery.runId" :base-id="delivery.pageSpecVersionId" :base="preview" :status="ticketStatus" :provider-label="callConditions.provider"
        :disabled="Boolean(busy) || Boolean(modelPreview || modelResult || proposal || attributeDraft) || simulateModel"
        @pending="livePending = $event" @candidate="setLiveCandidate" @inspect="inspectProposal" @saved="selectVersion(delivery, $event)" />
      <section v-if="delivery" class="binding-card ticket-delivery" aria-label="合成工单工程交付">
        <h2>03 · 合成工单工程交付</h2>
        <p v-if="!historyUnavailable" class="hint">先保存用户确认的 PageSpec 版本，按顺序执行规格信任校验、离线类型/构建与独立浏览器验收。门禁未通过不会标记通过。</p>
        <p v-if="delivery.pageSpecVersionId" class="hint">当前确认版本：{{ delivery.pageSpecVersionId }}</p>
        <aside v-if="ticketStatus?.available && delivery.pageSpecVersionId" aria-label="隔离交付交接">
          <h3>隔离交付交接</h3>
          <p v-if="deliveryVersion" class="hint">
            交接目标 V{{ previewVersion }} · {{ deliveryVersion.spec.page.title }} · 内容摘要前 12 位 {{ deliveryVersion.sourceHash.slice(0, 12) }}
          </p>
          <p v-if="handoff?.runId === delivery.runId && handoff.versionId !== delivery.pageSpecVersionId" role="status">
            已保存新版本，原交接引用不会自动更新。若要交付当前版本，请重新准备交接。
          </p>
          <p>仅在本机浏览器保存一条任务、版本和内容摘要引用，替换上次交接。不保存需求或凭证。</p>
          <button type="button" class="back" :disabled="Boolean(busy) || reviewingModel" @click="prepareHandoff">准备隔离交付</button>
          <p v-if="handoff?.versionId === delivery.pageSpecVersionId" role="status">
            已指定交接版本。停止真实模式，在仓库根目录运行 Start-TicketDelivery.ps1（指定 -NpmCache 和相同的 -Port）。
            用原浏览器访问同一地址，选择“导入外部契约 → 恢复交接版本”，核对版本后验收。
          </p>
        </aside>
        <p v-if="delivery.pageSpecCheck" class="ticket-status" role="status">
          PageSpec {{ delivery.pageSpecCheck.result }} · {{ delivery.pageSpecCheck.summary
            ?? (delivery.pageSpecCheck.stage === 'browser' ? delivery.pageSpecCheck.browser?.summary : delivery.pageSpecCheck.build.summary) }}
        </p>
        <p v-if="proposal || attributeDraft || liveCandidate" class="hint">交付只使用已保存的版本，不包含未确认的修改。</p>
        <button v-if="!historyUnavailable" class="browser-check-trigger" type="button" :disabled="ticketStatus?.available || Boolean(busy) || reviewingModel || (!delivery.pageSpecVersionId && Boolean(instruction || attributeDraft))" @click="checkPageSpec">
          {{ busy === 'page-spec-check' ? '正在验收 PageSpec…' : delivery.pageSpecVersionId ? '验收当前确认版本' : '保存并验收当前 PageSpec 版本' }}
        </button>
        <form v-if="delivery.pageSpecCheck?.result === 'failed' && delivery.pageSpecCheck.stage === 'browser'"
          class="page-copy-revision" @submit.prevent="revisePageSpecCopy">
          <p class="hint">浏览器失败时，可提议只改展示文案；修正版会生成子版本并从规格校验重新验收。</p>
          <label>页面标题<input v-model="pageCopyPatch.title" maxlength="80"></label>
          <label>页面说明<input v-model="pageCopyPatch.description" maxlength="80"></label>
          <label>处理记录标签<input v-model="pageCopyPatch.reasonLabel" maxlength="80"></label>
          <button type="submit" :disabled="Boolean(busy) || reviewingModel || !Object.values(pageCopyPatch).some(value => value.trim())">
            创建文案修正版并重新验收
          </button>
        </form>
        <button v-if="delivery.pageSpecVersionId" type="button" class="primary"
          :disabled="!versionDownloadReady || Boolean(busy)" @click="downloadTicket(true)">下载确认版本 ZIP</button>
        <h3 class="fixed-delivery">原始固定模板</h3>
        <p class="hint">下方构建和下载仅适用于原始固定工单，不包含自定义文案。</p>
        <p class="ticket-status" role="status">
          {{ busy === 'build' ? '正在离线构建…' : delivery.build?.summary ?? (delivery.buildEnabled ? '尚未构建' : '隔离构建未启用，请按本地指南启动服务。') }}
        </p>
        <div class="delivery-actions">
          <button type="button" class="primary" :disabled="!delivery.buildEnabled || Boolean(busy)" @click="buildTicket">
            {{ delivery.build && delivery.build.result !== 'passed' ? '重试隔离构建' : '开始隔离构建' }}
          </button>
          <button type="button" class="primary" :disabled="delivery.build?.result !== 'passed' || Boolean(busy)" @click="downloadTicket()">下载已验证 ZIP</button>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
h1 { margin:0 0 8px; font-size:24px }
h2 { margin:0 0 6px; font-size:19px }
h3 { margin:0 0 8px; font-size:14px }
.hint { margin:0; color:#52645a; font-size:13px }
.source-form,.error,.repair,.confirmation,.generated { margin-top:18px }
.file-pair,.bindings,.label-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; margin:12px 0 }
.file-pair label,.label-grid label { display:grid; gap:6px; min-width:0; font-size:13px; font-weight:600; overflow-wrap:anywhere }
input,textarea { width:100%; min-width:0; padding:8px; border:1px solid #b8c9bf; border-radius:6px; font:inherit; color:var(--ink); background:#fff }
.mapping-editor { display:grid; gap:10px }
.mapping-editor textarea { resize:vertical; font-family:ui-monospace,Consolas,monospace; font-size:12px; line-height:1.5 }
.error,.binding-card { overflow-wrap:anywhere }
.error p { margin:8px 0 0 }
.error ul { margin:6px 0 0; padding-left:20px }
.binding-card { padding:12px; border:1px solid var(--line); border-radius:8px; background:var(--wash) }
.binding-card dl { margin:0; font-size:13px }
.binding-card dl div { display:grid; grid-template-columns:minmax(70px,1fr) minmax(0,2fr); gap:8px; padding:4px 0 }
.binding-card dt { color:#52645a }
.binding-card dd { margin:0 }
.back { padding:7px 10px; border:1px solid var(--line); border-radius:6px; background:#fff; color:var(--deep); font:inherit; font-size:13px; cursor:pointer; margin-bottom:12px }
.ticket-delivery { margin-top:12px }
.design-header { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; margin:4px 0 14px }
.design-header h2 { margin:0 }
.design-header span { padding:6px 12px; background:var(--mint); color:var(--deep); border-radius:18px; font-size:13px }
.design-grid { display:grid; grid-template-columns:minmax(0,1fr) minmax(280px,28%); gap:16px }
.ticket-delivery > .hint { line-height:1.65 }
.call-conditions summary { cursor:pointer; padding:8px 0; color:var(--deep); font-weight:600 }
.call-conditions p { margin:0 0 4px }
.ticket-delivery > .model-mode { margin-top:12px; font-size:13px }
.ticket-delivery > button { margin:10px 8px 6px 0 }
.ticket-delivery button { overflow-wrap:anywhere; max-width:100% }
.history select,.copy-assist,.history label { min-width:0; max-width:100% }
@media(max-width:1050px) { .design-grid { grid-template-columns:minmax(0,1fr) } }
@media(max-width:680px) {
  .external-contract { padding:14px }
  .ticket-delivery button,.compare-controls button { min-height:44px }
  .ticket-delivery > button { margin-right:0 }
  .delivery-actions { gap:6px }
  .history select { font-size:13px }
}
.compare-controls { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin:0 0 12px; font-size:13px; color:var(--deep) }
.compare-controls button { padding:8px 12px; color:inherit; background:white; border:1px solid var(--line); border-radius:7px; font:inherit; cursor:pointer }
.compare-controls button[aria-pressed=true] { background:var(--deep); color:white }
.compare-controls button { scroll-margin-top:18px }
.fixed-delivery { margin-top:16px; padding-top:12px; border-top:1px solid var(--line) }
.copy-request { display:grid; gap:8px; margin-top:12px; font-size:14px }
.copy-request button { justify-self:start }
.copy-assist { display:grid; gap:8px; margin:10px 0 0; padding:10px; border:1px solid var(--line); border-radius:6px }
.copy-assist label { display:grid; gap:6px; font-size:13px }
.copy-assist select { width:100%; padding:8px; border:1px solid #b8c9bf; border-radius:6px; background:#fff; color:var(--ink); font:inherit }
.model-mode { display:flex; align-items:center; gap:8px }
.model-mode input { width:auto }
.model-preview { margin-top:12px }
.model-preview pre { max-height:260px; overflow:auto; white-space:pre-wrap }
.model-preview button { margin-top:8px }
.copy-review { width:100%; table-layout:fixed; border-collapse:collapse; font-size:14px }
.copy-review caption { padding:12px 0 6px; color:var(--deep); font-weight:600; text-align:left }
.copy-review :is(td,th) { padding:8px 6px; text-align:left; border-bottom:1px solid var(--line); vertical-align:top }
.copy-review th:first-child { width:22% }
.copy-review strong { color:var(--deep) }
.history { font-size:14px }
.history-count,.history dd strong { color:var(--deep); font-weight:650 }
.history summary { cursor:pointer; padding:8px 0 }
.history select { display:block; width:100%; padding:8px; margin:6px 0; border:1px solid var(--line); border-radius:6px }
.history button { margin:8px 0 0 }
.ticket-status { margin:8px 0; font-size:13px }
.delivery-actions { display:flex; gap:8px; flex-wrap:wrap }
.reimport { margin-bottom:0 }
.back:disabled { opacity:.5; cursor:not-allowed }
@media(max-width:680px) { .file-pair,.bindings,.label-grid { grid-template-columns:1fr } }
</style>
