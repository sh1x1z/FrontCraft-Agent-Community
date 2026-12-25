<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import RevisionEditor, { type RevisionPreview } from './RevisionPreview.vue'
import ExternalContract, { type TicketModelStatus } from './ExternalContract.vue'
import ReviewDialog, { type RequestReview, type ReviewUsage } from './ReviewDialog.vue'
import openapiDocument from './documents.openapi.json'
import pageMapping from './page-mapping.json'

type Phase = 'idle' | 'starting' | 'waiting_decision' | 'cancelled' | 'succeeded' | 'error'
type ToolTrace = { tool: string; input: string; result: string }
type EventRecord = { runId: string; seq: number; kind: string; summary: string; payload: Record<string, unknown> & { toolCalls?: ToolTrace[] } }
type RunMode = 'fixed' | 'simulated' | 'review' | 'live'
type ModelStatus = {
  reviewMaxCalls: number
  ticketLive?: TicketModelStatus
  provider: { available: boolean; provider: string; model: string | null; protocol: string | null; credentialConfigured: boolean }
  live: { model: string; maxCalls: number; budgetMicroCny: number; scope: string[]; available: boolean; canStart: boolean
    runId: string | null; canContinue: boolean; instructions: { design: string; edit: string } }
}
type SimulationUsage = { calls: number; inputTokens: number; outputTokens: number; unreportedUsage: number }
type Candidate = { id: string; layout: 'split' | 'table-drawer'; mode: RunMode; sourceHash: string; spec: Record<string, unknown> }
type RunSnapshot = {
  id: string; status: Phase; mode: RunMode; requirement: string; pendingDecision: { id: string; kind: string; version: number; options: string[] } | null
  execution?: { modelCalls: number; simulation?: SimulationUsage; review?: ReviewUsage; live?: ReviewUsage; checks: { build: string; browser: string } } | null
  candidates: Candidate[]; activeRevision: Candidate | null; lastEventSeq: number
}

const checkLabels: Record<string, string> = { not_run: '未执行', blocked: '阻塞', failed: '失败', passed: '通过' }
const apiBase = '/api'
const defaultRequirement = '设计一个知识库文档管理页面，优先使用 B 分栏'
const requirement = ref(defaultRequirement)
const externalSource = ref(false)
const ticketExample = ref(false)
const phase = ref<Phase>('idle')
const run = ref<RunSnapshot | null>(null)
const events = ref<EventRecord[]>([])
const preview = ref<RevisionPreview | null>(null)
const revisionNumber = computed(() => 1 + events.value.filter(event => event.kind.startsWith('revision.')).length)
const errorMessage = ref('')
const busy = ref(false)
const browserChecking = ref(false)
const exporting = ref(false)
const projectName = '文档管理'
const savedRunKey = 'frontcraft:last-run-id'
const decisionKind = 'layout-choice'
const reconnecting = ref(false)
let stream: EventSource | undefined
let retryTimer: number | undefined

class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message) }
}

const phaseLabel = computed(() => ({
  idle: '等待开始', starting: '正在生成候选', waiting_decision: '等待选择', cancelled: '已取消', succeeded: '已完成', error: '需要处理',
}[phase.value]))
const simulated = computed(() => run.value?.mode === 'simulated')
const liveRun = computed(() => run.value?.mode === 'live')
const reviewUsage = computed(() => run.value?.execution?.live ?? run.value?.execution?.review)
const modelStatus = ref<ModelStatus | null>(null)
const awaitingTerminal = ref(false)
const pendingReview = ref<RequestReview | null>(null)
let decideReview: (approved: boolean) => void
const selectedCandidate = computed(() => run.value?.activeRevision?.layout ?? '')
const browserCanRun = computed(() => run.value?.mode === 'fixed' && Boolean(run.value.activeRevision)
  && run.value.execution?.checks.build === 'passed' && !busy.value)
const exportCanRun = computed(() => run.value?.mode === 'fixed' && run.value.activeRevision?.layout === 'split'
  && run.value.execution?.checks.build === 'passed' && !busy.value)

async function requestJson<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetch(`${apiBase}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init.headers ?? {}) },
  })
  const payload = await response.json() as T & { error?: { message?: string } }
  if (!response.ok) throw new ApiError(response.status, payload.error?.message ?? `HTTP ${response.status}`)
  return payload
}

async function loadStatus() {
  try {
    modelStatus.value = await requestJson<ModelStatus>('/model/status', { method: 'GET' })
  } catch {
    modelStatus.value = null
    errorMessage.value = '无法读取模型状态，已关闭真实验收入口。请刷新重试。'
  }
}

async function confirmReview(approvalId: string, instruction: string, target: { contractId: string; requestKey: string } | { baseRevisionId: string }) {
  const review = await requestJson<RequestReview>('/model/preview', {
    method: 'POST', body: JSON.stringify({ approvalId, instruction, ...target }),
  })
  pendingReview.value = review
  const approved = await new Promise<boolean>(resolve => { decideReview = resolve })
  pendingReview.value = null
  if (approved) {
    awaitingTerminal.value = review.approval.mode === 'live'
    return review.confirmation
  }
  await requestJson('/model/dismiss', { method: 'POST', body: JSON.stringify({ approvalId, confirmation: review.confirmation }) })
  return null
}

async function exportCurrentRevision(): Promise<void> {
  const current = run.value
  if (!current || !exportCanRun.value) return
  busy.value = true
  exporting.value = true
  errorMessage.value = ''
  try {
    const response = await fetch(`${apiBase}/runs/${current.id}/export`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
    })
    if (!response.ok) {
      const payload = await response.json() as { error?: { message?: string } }
      throw new ApiError(response.status, payload.error?.message ?? `HTTP ${response.status}`)
    }
    const archive = await response.blob()
    const url = URL.createObjectURL(archive)
    const link = document.createElement('a')
    link.href = url
    link.download = 'frontcraft-documents-b-split.zip'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 0)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '工程导出失败'
  } finally {
    exporting.value = false
    busy.value = false
  }
}

async function runBrowserCheck(): Promise<void> {
  const current = run.value
  if (!current?.activeRevision || !browserCanRun.value) return
  const revisionId = current.activeRevision.id
  busy.value = true
  browserChecking.value = true
  errorMessage.value = ''
  try {
    await requestJson(`/revisions/${revisionId}/browser`, { method: 'POST', body: '{}' })
    await refreshRun(current.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '浏览器检查失败'
  } finally {
    browserChecking.value = false
    busy.value = false
  }
}

async function startDesign(mode?: 'review' | 'live'): Promise<void> {
  const instruction = mode === 'live' ? modelStatus.value?.live.instructions.design : requirement.value.trim()
  if (!instruction || busy.value) return
  busy.value = true
  const previous = phase.value
  phase.value = 'starting'
  errorMessage.value = ''
  stopFollowing()
  try {
    const project = await requestJson<{ id: string }>('/projects', { method: 'POST', body: JSON.stringify({ name: projectName }) })
    const contract = await requestJson<{ id: string }>(`/projects/${project.id}/contracts`, {
      method: 'POST', body: JSON.stringify({ document: openapiDocument, mapping: pageMapping }),
    })
    const target = { contractId: contract.id, requestKey: `workbench-${Date.now()}` }
    let review
    if (mode) {
      const { live, reviewMaxCalls } = await requestJson<ModelStatus>('/model/status', { method: 'GET' })
      const { model, budgetMicroCny, scope } = live
      const maxCalls = mode === 'live' ? live.maxCalls : reviewMaxCalls
      const approval = await requestJson<{ id: string }>('/model/approvals', {
        method: 'POST', body: JSON.stringify({ projectId: project.id, mode, model, maxCalls, budgetMicroCny, scope }),
      })
      const confirmation = await confirmReview(approval.id, instruction, target)
      if (!confirmation) {
        phase.value = previous
        if (run.value?.pendingDecision) followEvents(run.value.id)
        return
      }
      review = { mode, approvalId: approval.id, confirmation }
    }
    const createdRun = await requestJson<RunSnapshot>(`/projects/${project.id}/runs`, {
      method: 'POST', body: JSON.stringify({ ...target, requirement: instruction, ...review }),
    })
    localStorage.setItem(savedRunKey, createdRun.id)
    await showRun(createdRun)
  } catch (error) {
    phase.value = 'error'
    errorMessage.value = error instanceof Error ? error.message : '任务启动失败'
    if (mode === 'live') await loadStatus()
    if (run.value?.pendingDecision) scheduleRestore(run.value.id)
  } finally {
    awaitingTerminal.value = false
    busy.value = false
  }
}

async function finishDecision(choice: 'A' | 'B' | 'cancel'): Promise<void> {
  if (!run.value?.pendingDecision || busy.value) return
  busy.value = true
  errorMessage.value = ''
  try {
    stopFollowing()
    const action = choice === 'cancel' ? 'cancel' : 'decisions'
    const body = choice === 'cancel' ? {} : {
      decisionId: run.value.pendingDecision.id || decisionKind, version: run.value.pendingDecision.version, choice,
    }
    const completed = await requestJson<RunSnapshot>(`/runs/${run.value.id}/${action}`, {
      method: 'POST', body: JSON.stringify(body),
    })
    await showRun(completed)
  } catch (error) {
    phase.value = 'error'
    errorMessage.value = error instanceof Error ? error.message : '提交决策失败'
    scheduleRestore(run.value.id)
  } finally {
    busy.value = false
  }
}

function stopFollowing(): void {
  stream?.close()
  stream = undefined
  window.clearTimeout(retryTimer)
  reconnecting.value = false
}

function scheduleRestore(runId: string): void {
  stopFollowing()
  reconnecting.value = true
  retryTimer = window.setTimeout(() => void restoreRun(runId), 1500)
}

async function refreshRun(runId: string): Promise<void> {
  const snapshot = await requestJson<RunSnapshot>(`/runs/${runId}`, { method: 'GET' })
  const useSavedRequirement = !run.value && requirement.value === defaultRequirement
  await showRun(snapshot)
  if (useSavedRequirement) requirement.value = snapshot.requirement
}

async function openLiveRun(): Promise<void> {
  const runId = modelStatus.value?.live.runId
  if (!runId || busy.value) return
  busy.value = true
  stopFollowing()
  errorMessage.value = ''
  try {
    await refreshRun(runId)
    localStorage.setItem(savedRunKey, runId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '无法读取验收记录'
    if (run.value?.pendingDecision) followEvents(run.value.id)
    await loadStatus()
  } finally {
    busy.value = false
  }
}

async function restoreRun(runId: string | null = localStorage.getItem(savedRunKey)): Promise<void> {
  if (!runId || busy.value) return
  stopFollowing()
  busy.value = true
  errorMessage.value = ''
  try {
    await refreshRun(runId)
    if (!modelStatus.value) await loadStatus()
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      localStorage.removeItem(savedRunKey)
      run.value = null
      events.value = []
      phase.value = 'idle'
    } else {
      errorMessage.value = error instanceof Error ? error.message : '任务恢复失败'
      scheduleRestore(runId)
    }
  } finally {
    busy.value = false
  }
}

function lastSeq(timeline: EventRecord[] = events.value): number {
  return timeline.at(-1)?.seq ?? 0
}

function appendEvent(runId: string, event: EventRecord, timeline: EventRecord[] = events.value): void {
  if (event.runId !== runId) throw new Error('事件任务不匹配')
  if (event.seq <= lastSeq(timeline)) return
  if (event.seq !== lastSeq(timeline) + 1) throw new Error('任务时间线缺少事件')
  timeline.push(event)
}

async function showRun(snapshot: RunSnapshot): Promise<void> {
  const active = snapshot.activeRevision
  const nextPreview = active?.layout === 'split'
    ? await requestJson<RevisionPreview>(`/revisions/${active.id}`, { method: 'GET' })
    : null
  // Keep the current task visible until the new timeline has been validated.
  const timeline = run.value?.id === snapshot.id ? [...events.value] : []
  if (lastSeq(timeline) < snapshot.lastEventSeq) {
    const response = await fetch(`${apiBase}/runs/${snapshot.id}/events?after=${lastSeq(timeline)}`, { headers: { Accept: 'text/event-stream' } })
    if (!response.ok) throw new Error(`事件读取失败：HTTP ${response.status}`)
    if (!response.headers.get('content-type')?.startsWith('text/event-stream')) throw new Error('事件响应不是 SSE')
    const raw = await response.text()
    for (const block of raw.split('\n\n').filter(Boolean)) appendEvent(snapshot.id, parseEvent(block), timeline)
    if (lastSeq(timeline) < snapshot.lastEventSeq) throw new Error('任务时间线不完整')
  }
  if (snapshot.mode === 'live' && modelStatus.value) await loadStatus()
  preview.value = nextPreview
  events.value = timeline
  run.value = snapshot
  phase.value = snapshot.status
  if (snapshot.pendingDecision) {
    if (lastSeq() > snapshot.lastEventSeq) scheduleRestore(snapshot.id)
    else followEvents(snapshot.id)
  }
}

async function revise(change: { instruction: string } | { restoreParent: true }): Promise<void> {
  if (!run.value || !preview.value || busy.value) return
  const runId = run.value.id
  busy.value = true
  errorMessage.value = ''
  try {
    const baseRevisionId = preview.value.id
    let confirmation
    if (reviewUsage.value && 'instruction' in change) {
      confirmation = await confirmReview(reviewUsage.value.id, change.instruction, { baseRevisionId })
      if (!confirmation) return
    }
    const snapshot = await requestJson<RunSnapshot>(`/runs/${runId}/revisions`, {
      method: 'POST', body: JSON.stringify({ baseRevisionId, ...change, confirmation }),
    })
    await showRun(snapshot)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '修改失败'
    if (!(error instanceof ApiError) || (error.status === 409 && !liveRun.value)) {
      scheduleRestore(runId)
    } else if ((simulated.value || reviewUsage.value) && 'instruction' in change) {
      // A rejected model response may still consume tokens and add an event.
      try {
        await refreshRun(runId)
      } catch {
        scheduleRestore(runId)
      }
    }
  } finally {
    awaitingTerminal.value = false
    busy.value = false
  }
}

function followEvents(runId: string): void {
  const source = new EventSource(`${apiBase}/runs/${runId}/events?after=${lastSeq()}&follow=1`)
  stream = source
  const receive = (message: MessageEvent) => {
    if (source !== stream) return
    try {
      appendEvent(runId, JSON.parse(message.data))
      if (message.type === 'run.completed' || message.type === 'run.cancelled') void restoreRun(runId)
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '事件读取失败'
      scheduleRestore(runId)
    }
  }
  source.addEventListener('decision.accepted', receive as EventListener)
  source.addEventListener('run.completed', receive as EventListener)
  source.addEventListener('run.cancelled', receive as EventListener)
  source.onerror = () => { if (source === stream) scheduleRestore(runId) }
}

function parseEvent(block: string): EventRecord {
  const lines = block.split('\n')
  return JSON.parse(lines.find(line => line.startsWith('data: '))?.slice(6) ?? '{}') as EventRecord
}

onMounted(async () => {
  await restoreRun()
  if (!modelStatus.value && !reconnecting.value) await loadStatus()
})
onUnmounted(stopFollowing)

function layoutLabel(layout: Candidate['layout']): string {
  return layout === 'split' ? 'B · 列表分栏' : 'A · 表格抽屉'
}
</script>

<template>
  <div class="shell">
    <ReviewDialog v-if="pendingReview" :review="pendingReview" @decide="decideReview" />
    <header class="topbar">
      <div class="brand"><span class="brandmark">F</span><div><strong>FrontCraft</strong><small>AI FRONTEND WORKBENCH</small></div></div>
      <div class="topbar-meta"><span class="mode-pill"><i></i>{{ liveRun ? '真实验收' : reviewUsage ? '离线审批演练' : run ? (simulated ? '模拟模型模式' : '固定响应模式') : '本地工作台' }}</span><span v-if="modelStatus?.provider.available" class="provider-pill">{{ modelStatus.provider.provider === 'bailian' ? '阿里云百炼' : 'DeepSeek' }} · {{ modelStatus.provider.model }}</span><span class="version">M2 · 09</span></div>
    </header>

    <main>
      <div class="contract-source">
        <span>契约来源：{{ ticketExample ? '合成工单' : externalSource ? '外部 JSON' : '内置文档管理' }}</span>
        <button v-if="!externalSource" type="button" :disabled="busy" @click="ticketExample = true; externalSource = true">工单管理示例</button>
        <button type="button" :disabled="busy" @click="ticketExample = false; externalSource = !externalSource">{{ externalSource ? '返回内置示例' : '导入外部契约' }}</button>
      </div>
      <ExternalContract v-if="externalSource" :ticket-example="ticketExample"
        :ticket-status="modelStatus?.ticketLive" />
      <template v-else>
      <section class="hero">
        <div><p class="eyebrow">任务工作台</p><h1>把需求变成可确认的页面方案</h1><p class="hero-copy">先生成两个布局候选，确认方向后再进入实现。当前示例使用知识库文档管理契约。</p></div>
        <div class="status-card"><span>当前任务</span><strong>{{ reconnecting ? '正在重新连接…' : phaseLabel }}</strong><small v-if="run">{{ run.id }}</small><small v-else>尚未创建</small></div>
      </section>

      <section class="request-card">
        <div class="card-heading"><div><p class="eyebrow">01 · 需求</p><h2>告诉工作台要做什么</h2></div><span class="fixed-note">{{ modelStatus?.live.available ? '真实验收需终端确认 · 可能扣费' : '默认本地运行' }}</span></div>
        <label class="input-label" for="requirement">需求描述</label>
        <textarea id="requirement" v-model="requirement" rows="3" :disabled="busy" />
        <div class="request-footer"><span>来源：已确认的 documents OpenAPI 3.0 契约</span>
          <button v-if="modelStatus?.live.canStart" class="review-trigger live-trigger" :disabled="busy" @click="startDesign('live')">真实验收 · 固定样例</button>
          <button v-else-if="modelStatus?.live.runId && modelStatus.live.runId !== run?.id"
            class="review-trigger" :disabled="busy" @click="openLiveRun">
            {{ modelStatus.live.canContinue ? '继续真实验收' : '查看验收记录' }}
          </button>
          <button class="review-trigger" :disabled="busy || !requirement.trim()" @click="startDesign('review')">审批演练</button>
          <button class="primary" :disabled="busy || !requirement.trim()" @click="startDesign()">{{ busy && phase === 'starting' ? '正在生成…' : '开始设计' }}</button></div>
      </section>

      <p v-if="modelStatus?.live.available && !modelStatus.live.canStart && !modelStatus.live.runId" class="terminal-note">
        本轮已有请求预留，尚无可恢复任务。请核对终端记录和模型用量，勿重复发送。
      </p>
      <p v-if="awaitingTerminal" class="terminal-note" role="status">请到启动服务的终端核对请求并逐次确认，回车取消。确认后请等待结果，勿重复提交。</p>
      <p v-if="errorMessage" class="error" role="alert">{{ errorMessage }}</p>

      <section v-if="run" class="workspace-grid">
        <div class="main-column">
          <div class="section-heading"><div><p class="eyebrow">02 · 候选方案</p><h2>选择页面结构</h2></div><div class="decision-state">
            <span class="step-state">{{ run.status === 'waiting_decision' ? '需要你的决定' : run.status === 'cancelled' ? '已停止选择' : '已选定' }}</span>
            <button v-if="run.pendingDecision" type="button" :disabled="busy" class="cancel-run" @click="finishDecision('cancel')">取消任务</button>
          </div></div>
          <div class="candidate-grid">
            <article v-for="candidate in run.candidates" :key="candidate.id" class="candidate" :class="{ recommended: candidate.layout === 'split', selected: selectedCandidate === candidate.layout }">
              <div class="candidate-top"><span class="candidate-tag">{{ candidate.layout === 'split' ? '推荐主线' : '对照方案' }}</span><span v-if="selectedCandidate === candidate.layout" class="selected-mark">已选择</span></div>
              <h3>{{ layoutLabel(candidate.layout) }}</h3>
              <p v-if="candidate.layout === 'split'">连续核对失败原因时保持详情可见，1024px 以下自动变为抽屉。</p><p v-else>适合快速扫读多列信息，详情按需从操作列打开。</p>
              <div class="candidate-meta"><span>{{ candidate.spec.compactBelow }}px 响应断点</span><span>{{ candidate.mode === 'live' ? 'DeepSeek · 合成数据' : `${candidate.mode} fixture` }}</span></div>
              <button v-if="run.status === 'waiting_decision'" class="choice" :disabled="busy" @click="finishDecision(candidate.layout === 'split' ? 'B' : 'A')">选择此方案</button>
            </article>
          </div>
          <div v-if="run.activeRevision" class="active-card"><div><p class="eyebrow">03 · 当前版本</p><h2>{{ layoutLabel(run.activeRevision.layout) }}</h2><p>{{ preview ? '可在下方预览、修改和比较版本。' : '对照方案保留原始规格。' }}</p></div><span class="active-badge">{{ preview ? `版本 ${revisionNumber}` : '对照方案' }}</span></div>
          <RevisionEditor v-if="preview" :key="run.id" :revision="preview" :busy="busy" :version="revisionNumber"
            :live-instruction="liveRun ? modelStatus?.live.instructions.edit : undefined"
            :edit-locked="liveRun && (!modelStatus?.live.canContinue || modelStatus.live.runId !== run.id || reviewUsage?.status !== 'active')"
            @edit="revise({ instruction: $event })" @restore="revise({ restoreParent: true })" />
        </div>

        <aside class="timeline-card">
          <section v-if="run.execution" class="execution-status" aria-label="本次任务的执行记录">
            <p class="eyebrow">本次任务</p>
            <dl>
              <div><dt>真实模型</dt><dd>{{ run.execution.modelCalls }} 次</dd></div>
              <template v-if="reviewUsage">
                <div v-if="!liveRun"><dt>演练调用</dt><dd>{{ reviewUsage.calls }} / {{ reviewUsage.maxCalls }} 次</dd></div>
                <div><dt>{{ liveRun ? '估算费用' : '模拟费用' }}</dt><dd>¥{{ (reviewUsage.spentMicroCny / 1e6).toFixed(6) }} / ¥{{ reviewUsage.budgetMicroCny / 1e6 }}</dd></div>
                <div><dt>{{ liveRun ? '报告用量' : '模拟用量' }}</dt><dd>{{ reviewUsage.inputTokens }} 输入 / {{ reviewUsage.outputTokens }} 输出</dd></div>
                <div v-if="reviewUsage.status === 'blocked'">{{ reviewUsage.unreportedUsage ? '用量未知' : '用量超过预留' }}，已暂停</div>
                <div v-else-if="reviewUsage.status === 'exhausted'">已达到{{ liveRun ? '验收' : '演练' }}预算或次数上限</div>
              </template>
              <template v-if="run.execution.simulation">
                <div><dt>模拟调用</dt><dd>{{ run.execution.simulation.calls }} 次</dd></div>
                <div><dt>模拟用量</dt><dd>{{ run.execution.simulation.inputTokens }} 输入 / {{ run.execution.simulation.outputTokens }} 输出</dd></div>
                <div v-if="run.execution.simulation.unreportedUsage"><dt>模拟用量未知</dt><dd>{{ run.execution.simulation.unreportedUsage }} 次</dd></div>
              </template>
              <div><dt>构建</dt><dd>{{ checkLabels[run.execution.checks.build] ?? '待核对' }}</dd></div>
              <div class="browser-check-row"><dt>浏览器检查</dt><dd>{{ checkLabels[run.execution.checks.browser] ?? '待核对' }}</dd></div>
            </dl>
            <div v-if="run.mode === 'fixed' && run.activeRevision" class="browser-check-actions">
              <button class="browser-check-trigger" type="button" :disabled="!browserCanRun" @click="runBrowserCheck">
                {{ browserChecking ? '正在检查…' : '执行浏览器检查' }}
              </button>
              <button v-if="run.activeRevision.layout === 'split'" class="browser-check-trigger" type="button"
                :disabled="!exportCanRun" @click="exportCurrentRevision">
                {{ exporting ? '正在打包…' : '导出已验证 ZIP' }}
              </button>
              <small class="browser-check-note">{{ run.execution.checks.build === 'passed' ? '仅检查和导出当前构建通过的 B 版本。' : '请先让当前版本构建通过。' }}</small>
            </div>
          </section>
          <div class="section-heading">
            <div><p class="eyebrow">活动记录</p><h2>任务时间线</h2></div>
            <span class="event-count">{{ events.length }} events</span>
          </div>
          <ol class="timeline">
            <li v-for="event in events" :key="event.seq">
              <span class="event-dot"></span>
              <div>
                <strong>{{ event.summary }}</strong><small>#{{ event.seq }} · {{ event.kind }}</small>
                <details v-if="event.payload.toolCalls?.length" class="tool-trace">
                  <summary>工具调用 · {{ event.payload.toolCalls.length }} 次</summary>
                  <div v-for="call in event.payload.toolCalls" :key="call.tool">
                    <code>{{ call.tool }}</code>
                    <p>输入　{{ call.input }}</p><p>结果　{{ call.result }}</p>
                  </div>
                </details>
              </div>
            </li>
          </ol>
          <p v-if="!events.length" class="empty">开始任务后会在这里看到可回放的事件。</p>
        </aside>
      </section>

      <section v-else class="empty-state"><div class="empty-icon">✦</div><h2>先从一条需求开始</h2><p>工作台会保存候选方案和决策事件，方便断线后继续。</p></section>
      </template>
    </main>
  </div>
</template>

<style>
:root{font-family:Inter,"Segoe UI","Microsoft YaHei",sans-serif;color:#17251f;background:#f4f6f2;font-synthesis:none;text-rendering:optimizeLegibility;--ink:#17251f;--muted:#77817b;--line:#e5e9e4;--green:#197653;--deep:#1b4938;--mint:#e6f4ed;--paper:#fff;--wash:#f8faf8;--red:#b74840;--redbg:#fff0ed}*{box-sizing:border-box}body{margin:0;min-width:320px}.shell{min-height:100vh}.topbar{height:68px;background:#fff;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;padding:0 max(24px,calc((100% - 1280px)/2));}.brand{display:flex;align-items:center;gap:10px}.brandmark{width:30px;height:30px;border-radius:9px;background:#173d30;color:#fff;display:grid;place-items:center;font-weight:750}.brand small{display:block;color:#909992;font-size:10px;letter-spacing:.13em;font-weight:650;margin-top:2px}.topbar-meta{display:flex;align-items:center;gap:18px;color:var(--muted);font-size:12px}.mode-pill{border:1px solid #d2e7da;background:#f1faf4;border-radius:999px;color:var(--green);padding:7px 11px}.mode-pill i{display:inline-block;width:7px;height:7px;border-radius:50%;background:#58a57b;margin-right:6px}.provider-pill{border:1px solid #e3e9e4;background:#fbfcfb;border-radius:999px;color:#5e6d64;padding:7px 10px}.version{font-variant-numeric:tabular-nums}.shell main{max-width:1280px;margin:auto;padding:34px 28px 70px}.hero{display:flex;justify-content:space-between;align-items:end;gap:24px;margin-bottom:24px}.eyebrow{margin:0 0 7px;color:var(--green);font-size:11px;font-weight:750;letter-spacing:.12em;text-transform:uppercase}.hero h1{font-size:30px;letter-spacing:-.045em;margin:0 0 8px}.hero-copy{margin:0;color:var(--muted);font-size:13px}.status-card{min-width:170px;border:1px solid var(--line);border-radius:10px;background:#fff;padding:13px 15px}.status-card span,.status-card small{display:block;color:var(--muted);font-size:11px}.status-card strong{display:block;margin:3px 0;font-size:14px}.request-card,.active-card,.timeline-card{border:1px solid var(--line);border-radius:12px;background:var(--paper);box-shadow:0 12px 35px #263c3008}.request-card{padding:22px;margin-bottom:26px}.card-heading,.section-heading{display:flex;justify-content:space-between;align-items:start;gap:16px}.card-heading h2,.section-heading h2,.active-card h2{margin:0;font-size:19px;letter-spacing:-.03em}.fixed-note,.step-state,.event-count{color:var(--muted);font-size:11px}.fixed-note{padding:6px 9px;background:var(--wash);border-radius:999px}.input-label{display:block;margin:20px 0 7px;color:var(--muted);font-size:11px}textarea{width:100%;resize:vertical;border:1px solid var(--line);border-radius:8px;padding:12px;color:var(--ink);font:inherit;font-size:13px;line-height:1.6;outline:none}textarea:focus{border-color:#8db9a0;box-shadow:0 0 0 3px #e6f4ed}.request-footer{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-top:12px;color:var(--muted);font-size:11px}.primary,.choice{border:0;border-radius:8px;background:var(--deep);color:#fff;padding:10px 15px;font:inherit;font-size:12px;font-weight:650;cursor:pointer}.primary:disabled,.choice:disabled{opacity:.45;cursor:not-allowed}.error{padding:12px;border:1px solid #f1d2ce;border-radius:8px;background:var(--redbg);color:#91423c;font-size:12px}.workspace-grid{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(270px,.65fr);gap:16px}.main-column{min-width:0}.candidate-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px;margin-top:14px}.candidate{border:1px solid var(--line);border-radius:11px;background:#fff;padding:18px;min-height:230px;display:flex;flex-direction:column}.candidate.recommended{border-color:#a6cdb6;box-shadow:0 7px 20px #19765312}.candidate.selected{background:#f5fbf7}.candidate-top{display:flex;justify-content:space-between;min-height:18px}.candidate-tag,.selected-mark{font-size:10px;color:var(--green);font-weight:700}.candidate h3{font-size:17px;margin:17px 0 8px}.candidate p{color:var(--muted);font-size:12px;line-height:1.65;margin:0}.candidate-meta{display:flex;justify-content:space-between;gap:8px;margin-top:auto;padding-top:17px;color:#929c95;font-size:10px}.choice{margin-top:12px;background:#fff;color:var(--deep);border:1px solid #b8d3c1}.selected .choice{display:none}.active-card{display:flex;justify-content:space-between;align-items:center;gap:20px;padding:18px;margin-top:16px}.active-card p{color:var(--muted);font-size:12px;margin:7px 0 0}.active-badge{white-space:nowrap;border-radius:999px;background:var(--mint);color:var(--green);font-size:11px;padding:7px 10px}.timeline-card{padding:19px}.timeline{list-style:none;margin:20px 0 0;padding:0}.timeline li{position:relative;display:flex;gap:12px;padding:0 0 18px}.event-dot{width:9px;height:9px;flex:0 0 9px;margin-top:4px;border-radius:50%;background:#91bea4;box-shadow:0 0 0 4px #edf7f0}.timeline li:not(:last-child)::after{content:"";position:absolute;left:4px;top:16px;bottom:0;width:1px;background:#dfe9e1}.timeline strong,.timeline small{display:block}.timeline strong{font-size:12px;font-weight:650}.timeline small{margin-top:4px;color:var(--muted);font-size:10px}.empty-state{text-align:center;padding:90px 20px;color:var(--muted)}.empty-icon{width:42px;height:42px;margin:0 auto 14px;border-radius:13px;background:var(--mint);color:var(--green);display:grid;place-items:center;font-size:21px}.empty-state h2{color:var(--ink);font-size:18px;margin:0 0 7px}.empty-state p{font-size:12px;margin:0}@media(max-width:800px){.hero{display:block}.status-card{margin-top:18px}.workspace-grid{grid-template-columns:1fr}.candidate-grid{grid-template-columns:1fr}.request-footer{align-items:flex-start;flex-direction:column}.primary{width:100%}.topbar{padding:0 16px}.topbar-meta{gap:8px}.version{display:none}.shell main{padding:25px 16px 50px}}
.contract-source { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; margin-bottom:18px; color:#52645a; font-size:13px }
.contract-source button { border:1px solid var(--line); border-radius:8px; padding:8px 12px; color:var(--deep); background:#fff; font:inherit; cursor:pointer }
.contract-source button:disabled { opacity:.5; cursor:not-allowed }
.contract-source span { margin-right:auto }
@media(max-width:540px) {
  .contract-source span { flex-basis:100% }
  .contract-source button { flex:1; min-height:44px }
  .topbar .brand small { display:none }
}
.review-trigger { border:1px solid var(--line); border-radius:8px; padding:9px 14px; color:var(--deep); background:white; cursor:pointer; margin-left:auto; font:inherit; font-size:12px }
@media(max-width:800px){.review-trigger { width:100% }}
.execution-status { margin-bottom:18px; border-bottom:1px solid var(--line) }
.execution-status dl { font-size:12px; margin:12px 0 16px }
.execution-status dl div { display:flex; justify-content:space-between; margin-top:6px }
.execution-status dd { margin:0; color:var(--muted) }
.browser-check-actions { margin:0 0 16px }
.browser-check-trigger { width:100%; margin-top:8px; border:1px solid var(--line); border-radius:7px; padding:8px 10px; background:white; color:var(--deep); cursor:pointer; font:inherit; font-size:12px }
.browser-check-trigger:disabled { opacity:.45; cursor:not-allowed }
.browser-check-note { display:block; color:var(--muted); line-height:1.5 }
.decision-state { display:flex; flex-direction:column; align-items:flex-end; gap:5px }
.cancel-run { padding:5px 9px; border:1px solid var(--line); background:white; border-radius:6px; cursor:pointer; color:#91423c; font-size:12px }
.cancel-run:disabled { cursor:default; opacity:.5 }
.tool-trace { margin-top:8px; font-size:12px; color:var(--muted); overflow-wrap:anywhere }
.tool-trace summary { cursor:pointer; color:var(--green) }
.tool-trace div { background:var(--wash); padding:10px; border-radius:7px; margin-top:7px }
.tool-trace code { font-weight:600; color:var(--ink) }
.tool-trace p { margin:5px 0 0; line-height:1.5 }
.terminal-note { position:sticky; top:10px; z-index:2; border-radius:10px; background:#fff2d9; padding:14px; font-size:14px; color:#734014 }
.live-trigger { color:#83440d; border-color:#e5c8aa }
:focus-visible { outline: 3px solid #0b6946; outline-offset: 2px; }
textarea:focus-visible { outline: 3px solid #0b6946; outline-offset: 2px; }
</style>
