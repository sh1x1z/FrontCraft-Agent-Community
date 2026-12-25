<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { matchesResult, type LiveResult } from './ticketLive'
import type { ExternalPageSpec } from './ExternalPreview.vue'
import TicketLiveSubmit from './TicketLiveSubmit.vue'
import { compareVersions } from './ticketDesigner'
import type { SavedPageSpec, TicketModelStatus } from './ExternalContract.vue'

const props = defineProps<{ runId: string; baseId?: string; base: ExternalPageSpec; recovered: boolean; status: TicketModelStatus; providerLabel: string; disabled: boolean }>()
const emit = defineEmits<{ pending: [boolean]; candidate: [spec?: ExternalPageSpec]; inspect: []; saved: [version: SavedPageSpec] }>()
const submitting = ref(false)
const received = ref<LiveResult>()
const submitError = ref('')
const saving = ref(false)
const savedId = ref('')
const saveError = ref('')
const reviewing = computed(() => received.value?.status === 'ready')
watch(received, result => emit('candidate', result?.spec ?? undefined))
const scope = ['requirement', 'current_copy', 'current_display', 'tool_definitions']
const examples = [
  { label: '修改标题', text: '把标题改为「晨班工单」' },
  { label: '调整密度', text: '列表改为紧凑' },
  { label: '修改处理记录', text: '处理记录标签改为「跟进反馈」' },
]

function fillExample(text: string) {
  if (previewFieldLocked.value || needsApproval.value || previewRequirement.value) return
  previewRequirement.value = text
  requirementField.value?.focus()
}

const calls = ref(1)
const pending = ref(false)
const approvalId = ref('')
const approval = ref<TicketLiveApproval>()
const statusPending = ref(false)
const statusError = ref('')
const requirementField = ref<HTMLTextAreaElement>()
const previewRequirement = ref('')
const preview = ref<TicketLivePreview>()
const previewPending = ref(false)
const previewError = ref('')
const cancellationMessage = ref('')
const previewExpired = ref(false)
const error = ref('')
const recoveryMessage = ref('')
const pendingCancellation = ref('')
const controller = new AbortController()
let previewExpiryTimer: number | undefined
onUnmounted(() => {
  controller.abort()
  window.clearTimeout(previewExpiryTimer)
})

type TicketLiveApproval = {
  id: string; runId: string; mode: 'ticket-live'; provider: string; model: string; scope: string[]
  maxCalls: number; budgetMicroCny: number; calls: number; spentMicroCny: number
  requiresReapproval?: boolean; requiresTerminalConfirmation: boolean; status: 'active' | 'exhausted'
}
type TicketLivePreview = {
  id: string; runId: string; approvalId: string; baseId: string | null; sourceHash: string
  mode: 'ticket-live'; expiresAt: number; reservedMicroCny: number; payload: Record<string, unknown>
}

function matchesScope(value: unknown) {
  return Array.isArray(value) && value.length === scope.length && scope.every((field, i) => value[i] === field)
}

function allowedCalls(status: TicketModelStatus) {
  if (status.available !== true || status.requiresApproval !== true || status.terminalConfirmationConfigured !== true
      || status.hasUnsettledRequest !== false || !matchesScope(status.scope)
      || !Number.isInteger(status.maxCalls) || status.maxCalls < 1 || status.maxCalls > 2
      || !Number.isInteger(status.budgetMicroCny) || status.budgetMicroCny > 50_000
      || !Number.isInteger(status.reservedMicroCny) || status.reservedMicroCny < 1) return 0
  return Math.min(status.maxCalls, Math.floor(status.budgetMicroCny / status.reservedMicroCny))
}

const limit = computed(() => allowedCalls(props.status))
const budget = computed(() => calls.value * props.status.reservedMicroCny)
const createLocked = computed(() => props.disabled || pending.value || Boolean(approvalId.value || error.value))
const previewLocked = computed(() => Boolean(received.value) || props.disabled || submitting.value || Boolean(submitError.value) || statusPending.value || previewPending.value
  || Boolean(preview.value && !previewExpired.value) || !approvalId.value || !previewRequirement.value.trim())
const previewFieldLocked = computed(() => Boolean(received.value) || props.disabled || submitting.value || Boolean(submitError.value) || statusPending.value || previewPending.value
  || Boolean(preview.value && !previewExpired.value) || !approvalId.value)
const needsApproval = computed(() => approval.value?.requiresReapproval || approval.value?.status === 'exhausted')
const approvalStatus = computed(() => approval.value?.status === 'active' ? 'active' : 'exhausted')
const approvalSpent = computed(() => ((approval.value?.spentMicroCny ?? 0) / 1e6).toFixed(6))
const approvalRemaining = computed(() => Math.max(0, (approval.value?.budgetMicroCny ?? 0)
  - (approval.value?.spentMicroCny ?? 0)) / 1e6)
const generationStep = computed(() => {
  if (submitError.value) return '已停止 · 请先核对账本，勿重新发送'
  if (submitting.value) return '3/5 · 核对终端，等待结果'
  if (saving.value) return '5/5 · 保存版本中'
  if (saveError.value && received.value) return '保存未确认 · 请核对版本历史'
  if (received.value) return reviewing.value ? '4/5 · 审阅差异和预览' : '4/5 · 查看反馈，未创建版本'
  if (preview.value) return previewExpired.value ? '预览失效 · 未执行' : '3/5 · 核对请求，尚未提交'
  if (savedId.value && savedId.value === props.baseId && !previewRequirement.value) return '5/5 · 已保存，可准备交付'
  if (needsApproval.value) return '1/5 · 后续请求须重新审批'
  return approval.value ? '2/5 · 填写需求并预览' : '1/5 · 创建单次或限次审批'
})
const scopeLabels: Record<string, string> = {
  requirement: '本轮需求', current_copy: '当前文案', current_display: '当前展示设置', tool_definitions: '工具定义',
}

function scopeLabel(value: string) {
  return scopeLabels[value] ?? value
}

function isApproval(value: unknown): value is TicketLiveApproval {
  const record = value as Partial<TicketLiveApproval> | null
  return Boolean(record && typeof record.id === 'string' && record.id
    && record.runId === props.runId && record.mode === 'ticket-live'
    && typeof record.provider === 'string' && typeof record.model === 'string'
    && matchesScope(record.scope) && Number.isInteger(record.maxCalls)
    && Number.isInteger(record.budgetMicroCny) && Number.isInteger(record.calls)
    && Number.isInteger(record.spentMicroCny)
    && record.requiresTerminalConfirmation === true
    && (record.status === 'active' || record.status === 'exhausted'))
}

function isPreview(value: unknown): value is TicketLivePreview {
  const record = value as Partial<TicketLivePreview> | null
  return Boolean(record && typeof record.id === 'string' && record.id
    && record.runId === props.runId && record.approvalId === approvalId.value
    && record.mode === 'ticket-live' && typeof record.sourceHash === 'string'
    && record.baseId === (props.baseId ?? null)
    && (record.baseId === null || typeof record.baseId === 'string' || typeof record.baseId === 'undefined')
    && Number.isInteger(record.expiresAt) && Number.isInteger(record.reservedMicroCny)
    && record.payload !== null && typeof record.payload === 'object')
}

function schedulePreviewExpiry(expiresAt: number) {
  window.clearTimeout(previewExpiryTimer)
  const delay = Math.max(0, expiresAt * 1000 - Date.now())
  previewExpiryTimer = window.setTimeout(() => { previewExpired.value = true }, delay)
}

watch(() => props.baseId ?? null, (nextBase, previousBase) => {
  if (nextBase === previousBase || !preview.value) return
  void dismissPreview()
})

async function refreshApproval() {
  if (!approvalId.value || statusPending.value) return
  statusPending.value = true
  statusError.value = ''
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(props.runId)}/ticket-model/live/approvals/${encodeURIComponent(approvalId.value)}`, {
      cache: 'no-store', redirect: 'error', signal: controller.signal,
    })
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const record: unknown = await response.json()
    if (!isApproval(record) || record.id !== approvalId.value || (!record.requiresReapproval &&
        (record.provider !== props.status.provider || record.model !== props.status.model))) throw new Error('审批状态回执与当前任务不符')
    approval.value = record
  } catch {
    if (!controller.signal.aborted) statusError.value = '无法读取审批状态，请核对本地服务。'
  } finally {
    statusPending.value = false
  }
}

async function recoverLatest() {
  if (createLocked.value) return
  pending.value = true
  recoveryMessage.value = ''
  const prefix = `/api/runs/${encodeURIComponent(props.runId)}/ticket-model/live`
  const options = { cache: 'no-store', redirect: 'error', signal: controller.signal } as const
  try {
    const response = await fetch(prefix + '/latest', options)
    if (!response.ok) throw new Error('无法读取请求')
    const latest = await response.json()
    const { approval: record, request } = latest.recoverable ?? latest
    if (!request) {
      recoveryMessage.value = '本任务没有真实请求记录。'
      return
    }
    if (!isApproval(record) || (!record.requiresReapproval &&
        (record.provider !== props.status.provider || record.model !== props.status.model))
        || request.runId !== props.runId || request.approvalId !== record.id || !request.id || props.disabled) {
      throw new Error('原请求与当前配置不匹配')
    }
    if (latest.recoverable && latest.request?.status === 'preview') {
      recoveryMessage.value = '已恢复已结算结果。另有未执行预览，未恢复发送，过期后失效。'
    }
    if (request.status === 'preview') {
      pendingCancellation.value = request.id
      recoveryMessage.value = '存在未执行预览。只能取消，不能恢复发送。'
    } else if (request.status === 'consumed') {
      const resultResponse = await fetch(`${prefix}/approvals/${encodeURIComponent(record.id)}/results/${encodeURIComponent(request.id)}`, options)
      const result = resultResponse.ok && await resultResponse.json()
      if (props.disabled || !result) throw new Error('没有可恢复结果')
      if (result.versionId && result.versionId === props.baseId) savedId.value = result.versionId
      else if (request.baseId === (props.baseId ?? null) && matchesResult(result, request, props.base)) received.value = result
      else throw new Error('提案已过期')
    } else {
      recoveryMessage.value = '最近预览已取消或过期，未重发。'
      return
    }
    approvalId.value = record.id
    approval.value = record
    calls.value = record.maxCalls
  } catch {
    if (!controller.signal.aborted) recoveryMessage.value = '没有与当前基准匹配的可用结果，请核对用量和版本，勿重试发送。'
  } finally {
    pending.value = false
  }
}

function rewriteRequirement() {
  received.value = undefined
  previewRequirement.value = ''
  requestAnimationFrame(() => requirementField.value?.focus())
}

function resetApproval() {
  if (!needsApproval.value || reviewing.value || submitting.value || submitError.value) return
  approvalId.value = ''
  approval.value = undefined
  calls.value = 1
  previewRequirement.value = ''
  received.value = undefined
  statusError.value = ''
  recoveryMessage.value = ''
}

async function createApproval() {
  if (createLocked.value || !Number.isInteger(calls.value) || calls.value < 1 || calls.value > limit.value) return
  const { runId, status } = props
  const terms = { provider: status.provider, model: status.model, maxCalls: calls.value, budgetMicroCny: budget.value, scope }
  const { signal } = controller
  pending.value = true
  let submitted = false
  try {
    const check = await fetch('/api/model/status', { cache: 'no-store', redirect: 'error', signal })
    const current: TicketModelStatus | undefined = check.ok ? (await check.json()).ticketLive : undefined
    if (signal.aborted || props.disabled) return
    if (current?.hasUnsettledRequest) {
      error.value = '有未结算用量，已暂停创建审批。请先核对供应商用量。'
      return
    }
    if (!current || allowedCalls(current) < terms.maxCalls || current.provider !== terms.provider
        || current.model !== terms.model || current.reservedMicroCny !== status.reservedMicroCny
        || current.budgetMicroCny !== status.budgetMicroCny || current.maxCalls !== status.maxCalls) {
      error.value = '服务配置已变化或不可用。未创建审批，请刷新后重新核对。'
      return
    }
    submitted = true
    const response = await fetch(`/api/runs/${encodeURIComponent(runId)}/ticket-model/live/approvals`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(terms),
      redirect: 'error', signal,
    })
    if (response.status !== 201) {
      error.value = `未取得审批回执（HTTP ${response.status}），请核对本地服务，勿重复提交。`
      return
    }
    const receipt = await response.json()
    if (typeof receipt?.id !== 'string' || !receipt.id || receipt.runId !== runId || receipt.mode !== 'ticket-live'
        || receipt.provider !== terms.provider || receipt.model !== terms.model || !matchesScope(receipt.scope)
        || receipt.maxCalls !== terms.maxCalls || receipt.budgetMicroCny !== terms.budgetMicroCny
        || receipt.requiresTerminalConfirmation !== true || receipt.status !== 'active'
        || receipt.calls !== 0 || receipt.spentMicroCny !== 0) {
      error.value = '审批回执与本次申请不符。请核对本地服务，勿重复提交。'
      return
    }
    approvalId.value = receipt.id
    approval.value = receipt
    await refreshApproval()
  } catch {
    if (!signal.aborted) error.value = submitted
      ? '未能核实审批回执，创建结果未知。请核对本地服务，勿重复提交。'
      : '无法复核服务状态。未创建审批，请刷新后重新核对。'
  } finally {
    pending.value = false
  }
}

async function createPreview() {
  if (previewLocked.value || needsApproval.value) return
  received.value = undefined
  savedId.value = ''
  saveError.value = ''
  const requirement = previewRequirement.value.trim()
  previewPending.value = true
  previewError.value = ''
  cancellationMessage.value = ''
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(props.runId)}/ticket-model/live/preview`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approvalId: approvalId.value, requirement,
        ...(props.baseId ? { baseId: props.baseId } : {}) }),
      redirect: 'error', signal: controller.signal,
    })
    if (response.status !== 201) throw new Error(`HTTP ${response.status}`)
    const record: unknown = await response.json()
    if (!isPreview(record)) {
      previewError.value = '预览回执与当前审批不符。未展示预览，请重新核对页面基准。'
      return
    }
    previewExpired.value = false
    preview.value = record
    schedulePreviewExpiry(record.expiresAt)
  } catch {
    if (!controller.signal.aborted) previewError.value = '未能创建未执行预览，请核对审批状态后重试。'
  } finally {
    previewPending.value = false
  }
}

function setSubmitting(value: boolean) {
  submitting.value = value
  emit('pending', value)
}

async function preflight() {
  const record = preview.value
  if (!record || props.disabled || previewPending.value || statusPending.value) return false
  const options = { cache: 'no-store', redirect: 'error', signal: controller.signal } as const
  await refreshApproval()
  const current = approval.value
  if (!current || current.requiresReapproval || statusError.value || current.status !== 'active'
      || current.budgetMicroCny - current.spentMicroCny < record.reservedMicroCny) return false
  const statusResponse = await fetch('/api/model/status', options)
  const status = statusResponse.ok && (await statusResponse.json()).ticketLive
  if (!status || !allowedCalls(status) || status.provider !== current.provider
      || status.model !== current.model || status.reservedMicroCny !== record.reservedMicroCny) return false
  const check = await fetch(`/api/runs/${encodeURIComponent(props.runId)}/ticket-model/live/approvals/${encodeURIComponent(current.id)}/previews/${encodeURIComponent(record.id)}`, options)
  const state = check.ok && await check.json()
  return !props.disabled && record === preview.value && state.status === 'preview'
    && state.id === record.id && state.runId === record.runId && state.approvalId === current.id
    && state.baseId === record.baseId && state.sourceHash === record.sourceHash
    && state.expiresAt === record.expiresAt && Date.now() < record.expiresAt * 1000
}

function finishSubmission(message: string, receipt?: unknown) {
  if (preview.value && matchesResult(receipt, preview.value, props.base)) received.value = receipt
  else if (!message) message = '结果与本次请求不匹配。请核对用量，勿重试。'
  window.clearTimeout(previewExpiryTimer)
  preview.value = undefined
  submitError.value = message
  void refreshApproval()
}

async function saveResult() {
  const result = received.value
  if (saving.value || props.disabled || !result?.spec || !result.review
      || result.baseId !== (props.baseId ?? null) || result.status !== 'ready') return
  saving.value = true
  saveError.value = ''
  const { approvalId, requestId, review } = result
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(props.runId)}/ticket-model/live/confirm`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, redirect: 'error',
      body: JSON.stringify({ approvalId, requestId, review }), signal: controller.signal,
    })
    if (response.status === 409) {
      saveError.value = '基准或审阅回执冲突，请恢复交付后核对最新版本。'
      return
    }
    const version = response.ok && await response.json()
    if (!version.id || version.runId !== props.runId || version.parentId !== result.baseId
        || !version.sourceHash || compareVersions(result.spec, version.spec).some(item => item.before !== item.after)) {
      throw new Error('版本回执不匹配')
    }
    previewRequirement.value = ''
    savedId.value = version.id
    received.value = undefined
    emit('saved', version)
  } catch {
    if (!controller.signal.aborted) saveError.value = '保存结果未知，请恢复交付核对版本。不要再次调用模型。'
  } finally {
    saving.value = false
  }
}

async function dismissPreview() {
  const requestId = preview.value?.id ?? pendingCancellation.value
  if (!requestId || previewPending.value || submitting.value) return
  if (previewExpired.value) {
    preview.value = undefined
    previewExpired.value = false
    window.clearTimeout(previewExpiryTimer)
    cancellationMessage.value = '已清除过期预览，未发送模型请求'
    return
  }
  previewPending.value = true
  previewError.value = ''
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(props.runId)}/ticket-model/live/dismiss`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approvalId: approvalId.value, requestId }),
      redirect: 'error', signal: controller.signal,
    })
    if (response.status !== 200) throw new Error(`HTTP ${response.status}`)
    preview.value = undefined
    previewExpired.value = false
    window.clearTimeout(previewExpiryTimer)
    pendingCancellation.value = ''
    recoveryMessage.value = ''
    cancellationMessage.value = '预览已取消，未发送模型请求'
  } catch {
    if (!controller.signal.aborted) previewError.value = '未能取消未执行预览，请核对本地服务。'
  } finally {
    previewPending.value = false
  }
}
</script>

<template>
  <section v-if="limit > 0" class="approval" aria-label="工单模型审批">
    <details>
      <summary><span>工单模型审批</span> · 切换到真实模型</summary>
      <p class="approval-state" role="status" aria-label="生成进度">{{ generationStep }}</p>
      <p><strong>真实模型模式 · 服务端已配置，未验证连通性</strong></p>
      <p><strong>{{ providerLabel }} / {{ status.model }}</strong> · 本次只在本地创建审批，不发送需求、不计费。</p>
      <p>后续外发范围：本轮需求、当前三项文案、涉及展示设置时的两个当前枚举，以及固定的操作、布局、字段和工具定义。</p>
      <p>不含契约正文、接口响应、代码或历史对话。每次真实发送仍需单独预览和终端确认。</p>
      <div class="terms">
        <label>调用次数上限
          <select v-model.number="calls" :disabled="createLocked">
            <option v-for="n in limit" :key="n" :value="n">{{ n }} 次</option>
          </select>
        </label>
        <span>本地预算 ¥{{ (budget / 1e6).toFixed(6) }}（每次预留 ¥{{ (status.reservedMicroCny / 1e6).toFixed(6) }}，非供应商扣费上限）</span>
      </div>
      <p v-if="approvalId && !submitting && !received && !submitError && !approval?.calls" role="status">审批已创建 · 未发送模型请求</p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <p v-else-if="disabled && !pending">请先结束当前操作并关闭模型模拟，再创建审批。</p>
      <button v-else-if="!approvalId" type="button" class="primary" :disabled="createLocked" @click="createApproval">
        {{ pending ? '正在核对并创建…' : '确认创建本地审批' }}
      </button>
      <button v-if="recovered && !approvalId" type="button" class="back" :disabled="createLocked" @click="recoverLatest">恢复最近真实结果</button>
      <p v-if="recoveryMessage" role="status">{{ recoveryMessage }}</p>
      <button v-if="pendingCancellation" type="button" class="back" :disabled="previewPending" @click="dismissPreview">取消原预览</button>
      <template v-if="approval">
        <div class="approval-state" role="status">
          审批状态 · {{ approvalStatus }} · 已用 {{ approval.calls }} / {{ approval.maxCalls }} 次 · 估算 ¥{{ approvalSpent }}
        </div>
        <section class="approval-summary" aria-label="审批详情">
          <h3>审批详情</h3>
          <p>审批预算 ¥{{ (approval.budgetMicroCny / 1e6).toFixed(6) }}</p>
          <p>剩余本地预算 ¥{{ approvalRemaining.toFixed(6) }}</p>
          <p>固定外发范围</p>
          <ul>
            <li v-for="item in approval.scope" :key="item">{{ scopeLabel(item) }}</li>
          </ul>
        </section>
        <button type="button" class="back" :disabled="statusPending || submitting" @click="refreshApproval">
          {{ statusPending ? '正在读取状态…' : '刷新审批状态' }}
        </button>
        <p v-if="statusError" role="alert">{{ statusError }}</p>
        <p v-if="approval.requiresReapproval" class="hint" role="status">原审批仅供查看 · {{ approval.provider }} / {{ approval.model }}。服务已重启，后续发送需重新审批。</p>
        <p v-else-if="approval.status === 'exhausted'" class="hint" role="status">审批已耗尽，不能创建新的真实调用预览</p>
        <button v-if="needsApproval && !reviewing && !submitError && !preview && !pendingCancellation"
          type="button" class="back" :disabled="disabled || submitting || statusPending" @click="resetApproval">重新申请审批</button>
        <div v-if="!pendingCancellation" class="preview-form">
          <label for="ticket-live-preview-requirement">真实调用预览需求</label>
          <textarea ref="requirementField" id="ticket-live-preview-requirement" v-model="previewRequirement" maxlength="2000" rows="2"
            :disabled="previewFieldLocked || needsApproval"
            placeholder="把标题改为「晨班工单」"></textarea>
          <div class="examples" role="group" aria-label="需求示例">
            <button v-for="example in examples" :key="example.label" type="button" class="back"
              :disabled="previewFieldLocked || needsApproval || Boolean(previewRequirement)"
              @click="fillExample(example.text)">{{ example.label }}</button>
          </div>
          <small>清空输入后可选示例。示例只填入草稿，不会提交；请勿填写密钥或个人信息。</small>
          <button type="button" class="back" :disabled="previewLocked || needsApproval" @click="createPreview">
            {{ previewPending && !preview ? '正在生成未执行预览…' : '生成未执行预览' }}
          </button>
        </div>
        <section v-if="preview" class="live-preview" aria-label="真实调用预览">
          <h3>真实调用预览 · {{ submitting ? '等待确认或结果' : previewExpired ? '已过期' : '未执行' }}</h3>
          <p v-if="previewExpired && !submitting" role="status">预览已过期，未发送模型请求</p>
          <template v-else>
            <p>预览有效期至 {{ new Date(preview.expiresAt * 1000).toLocaleTimeString() }}；本地预留 ¥{{ (preview.reservedMicroCny / 1e6).toFixed(6) }}。</p>
            <p>{{ providerLabel }} · {{ status.model }} · 本次 1 次 · 基准 {{ preview.baseId ?? '固定模板' }}</p>
            <details>
              <summary>查看完整请求（协议转换前）</summary>
              <pre>{{ JSON.stringify(preview.payload, null, 2) }}</pre>
            </details>
            <p>预览不计费。请在终端核对最终请求、摘要和单次费用约束；本地预留不是实际扣费上限。</p>
          </template>
          <TicketLiveSubmit v-if="!previewExpired || submitting" :key="preview.id"
            :run-id="runId" :approval-id="approvalId" :request-id="preview.id"
            :disabled="disabled || previewPending || statusPending || Boolean(needsApproval)"
            :preflight="preflight" @pending="setSubmitting" @finish="finishSubmission" />
          <button type="button" class="back" :disabled="previewPending || submitting" @click="dismissPreview">
            {{ previewPending ? '正在取消预览…' : previewExpired ? '移除已过期预览' : '取消未执行预览' }}
          </button>
        </section>
        <section v-if="received" aria-label="真实模型结果">
          <p role="status">已收到模型结果 · 输入 {{ received.usage.inputTokens }}、输出 {{ received.usage.outputTokens }} token</p>
          <template v-if="received.status === 'ready'">
            <h3>真实提案 · 尚未保存</h3>
            <table>
              <caption>真实提案差异</caption>
              <thead><tr><th>字段</th><th>当前值</th><th>建议值</th></tr></thead>
              <tbody><tr v-for="change in received.changes" :key="change.field">
                <th scope="row">{{ change.label }}</th><td>{{ change.before }}</td><td>{{ change.after }}</td>
              </tr></tbody>
            </table>
            <p>变更风险：{{ received.changeReview?.risk }} · {{ received.changeReview?.summary }}</p>
            <button type="button" class="back" @click="emit('inspect')">预览真实提案</button>
            <button type="button" class="primary" :disabled="saving || disabled" @click="saveResult">
              {{ saving ? '正在保存…' : '确认并保存真实版本' }}
            </button>
            <button type="button" class="back" :disabled="saving" @click="received = undefined">关闭真实提案</button>
            <p v-if="saveError" role="alert">{{ saveError }}</p>
          </template>
          <p v-else-if="received.status === 'clarification_required'">需要补充 · {{ received.question }}</p>
          <p v-else>需求超出固定工单范围，未生成版本。</p>
          <template v-if="received.status !== 'ready'">
            <p>请单独填写包含字段名和目标值的完整需求。不会附带上一轮问题或原文，仍须重新预览并确认。</p>
            <button v-if="!needsApproval" type="button" class="back"
              :disabled="statusPending || disabled" @click="rewriteRequirement">重新填写完整需求</button>
          </template>
        </section>
        <p v-if="savedId && savedId === baseId" role="status">真实版本已保存 · {{ savedId }}</p>
        <p v-if="submitError" role="alert">{{ submitError }} 当前提交已停止，不会自动重试。刷新后可从“导入外部契约 → 恢复交付”核对本地记录。</p>
        <p v-if="previewError" role="alert">{{ previewError }}</p>
        <p v-if="cancellationMessage" role="status">{{ cancellationMessage }}</p>
      </template>
    </details>
  </section>
</template>

<style scoped>
table { width:100%; border-collapse:collapse; table-layout:fixed }
td, th { text-align:left; padding:8px; border-bottom:1px solid var(--line) }
.live-preview pre { max-height:19rem; overflow:auto; white-space:pre-wrap; padding:12px; background:#fff }
.approval { margin-top:12px; padding:12px; border:1px solid var(--line); border-radius:8px; font-size:13px; line-height:1.65; overflow-wrap:anywhere }
summary { cursor:pointer; font-size:15px; font-weight:600; color:var(--deep) }
p { margin:8px 0 0 }
.terms { display:flex; align-items:center; flex-wrap:wrap; gap:8px 16px; margin:12px 0 }
select { margin-left:6px; padding:6px; border:1px solid var(--line); border-radius:6px; font:inherit; background:white }
[role="alert"] { color:#9a391b }
[role="status"] { color:var(--deep); font-weight:600 }
.approval-state { margin-top:10px; padding:8px; background:#f4f7fb; border-radius:6px }
.approval-summary { margin-top:10px; padding:10px; border:1px solid var(--line); border-radius:6px }
.approval-summary h3 { margin:0; font-size:14px }
.approval-summary p { margin-top:6px }
.approval-summary ul { margin:6px 0 0; padding-left:20px }
.examples { display:flex; flex-wrap:wrap; gap:8px }
.preview-form { display:grid; gap:8px; margin-top:12px; padding-top:12px; border-top:1px solid var(--line) }
textarea { width:100%; box-sizing:border-box; padding:8px; border:1px solid var(--line); border-radius:6px; font:inherit; resize:vertical }
.live-preview { margin-top:12px; padding:10px; border:1px dashed var(--line); border-radius:6px }
.live-preview h3 { margin:0; font-size:14px }
</style>
