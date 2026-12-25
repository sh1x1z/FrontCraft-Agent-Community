<script setup lang="ts">
import { onUnmounted, ref } from 'vue'

const props = defineProps<{
  runId: string; approvalId: string; requestId: string; disabled: boolean
  preflight: () => Promise<boolean>
}>()
const emit = defineEmits<{ pending: [boolean]; finish: [message: string, receipt?: unknown] }>()
const checked = ref(false)
const pending = ref(false)
const controller = new AbortController()
onUnmounted(() => controller.abort())

function submitFailure(status: number, code: unknown, reason: unknown): string {
  if (code === 'usage_unknown' || status === 502) return '用量未知，请核对供应商用量，勿重试。'
  if (status === 422 && code === 'budget_exhausted') {
    if (reason === 'ordinal_mismatch') return '本次未发送：账本序号与启动参数不符，请核对已用次数和授权。'
    if (reason === 'unsettled_usage') return '本次未发送：有历史用量未结算，请核对供应商用量。'
    if (reason === 'approval_limit') return '本次未发送：审批次数或预留预算不足。'
  }
  if (status === 400 && code === 'invalid_request') {
    if (reason === 'settled_decision_conflict') return '本地用量已结算，模型决策与返回字段冲突，未生成有效提案。'
    if (reason === 'settled_tool_shape') return '本地用量已结算，工具调用格式不符合要求，未生成有效提案。'
    if (reason === 'settled_invalid_result') return '本地用量已结算，模型结果校验失败，未生成有效提案。'
  }
  if (status === 400 || status === 422) return '请求或结果校验失败，请先核对本地账本及用量。'
  if (status === 409) return '终端未批准或基准冲突，请核对本地状态。'
  return '未取得有效回执，请核对用量，勿重试。'
}

async function submit() {
  if (pending.value || props.disabled || !checked.value) return
  const { runId, approvalId, requestId } = props
  pending.value = true
  emit('pending', true)
  let sent = false
  try {
    if (!await props.preflight() || controller.signal.aborted) {
      emit('finish', '未通过请求复核，未发送。请刷新后核对审批与基准。')
      return
    }
    sent = true
    const response = await fetch(`/api/runs/${encodeURIComponent(runId)}/ticket-model/live/submit`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, redirect: 'error',
      body: JSON.stringify({ approvalId, requestId }), signal: controller.signal,
    })
    const receipt = await response.json()
    if (response.ok && receipt.mode === 'ticket-live' && receipt.runId === runId
        && receipt.approvalId === approvalId && receipt.requestId === requestId) {
      emit('finish', '', receipt)
      return
    }
    emit('finish', submitFailure(response.status, receipt?.error?.code, receipt?.error?.reason))
  } catch {
    if (!controller.signal.aborted) emit('finish', sent ? '结果未知，请核对用量，勿重试。' : '服务复核失败，未发送。')
  } finally {
    pending.value = false
    emit('pending', false)
  }
}
</script>

<template>
  <div>
    <label><input v-model="checked" type="checkbox" :disabled="pending || disabled">已核对请求和费用限制</label>
    <button type="button" class="primary" :disabled="disabled || pending || !checked" @click="submit">
      提交并等待终端确认
    </button>
    <p v-if="pending" role="status">请在本地终端确认或拒绝。正在等待结果，请勿重复提交。</p>
  </div>
</template>

<style scoped>
label { display:block; margin:12px 0 }
</style>
