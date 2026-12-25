<script setup lang="ts">
import { onMounted, ref } from 'vue'

export type ReviewUsage = {
  id: string; mode: 'review' | 'live'; model: string; calls: number; maxCalls: number; budgetMicroCny: number; spentMicroCny: number
  inputTokens: number; outputTokens: number; unreportedUsage: number; status: string
}
export type RequestReview = {
  approval: ReviewUsage; payload: { input: string; tools: { name: string }[] }; reservedMicroCny: number; confirmation: string
}
const props = defineProps<{ review: RequestReview }>()
const emit = defineEmits<{ decide: [approved: boolean] }>()
const dialog = ref<HTMLDialogElement | null>(null)
onMounted(() => dialog.value?.showModal())
const live = props.review.approval.mode === 'live'
const input = JSON.parse(props.review.payload.input) as { instruction: string; operations?: string[]; layout?: string }
function amount(micro: number) { return (micro / 1000000).toFixed(6) }
</script>

<template>
  <dialog ref="dialog" aria-labelledby="review-title" @close="emit('decide', dialog?.returnValue === 'yes')">
    <p class="eyebrow">{{ review.approval.model }} · {{ live ? '真实验收' : '离线预览' }}</p>
    <h2 id="review-title">{{ live ? '预览单次付费请求' : '确认单次演练' }}</h2>
    <p v-if="live">只发送下列固定合成样例，不发送输入框内容。终端确认后将向 DeepSeek 发送一次请求，可能扣费。预览 5 分钟内有效。</p>
    <p v-else>本次只使用本地模拟响应，不会外发或扣费。请检查拟发送的内容，勿填写密钥或真实文档。</p>
    <blockquote>{{ input.instruction }}</blockquote>
    <p>上下文：{{ input.operations?.join('、') ?? input.layout }}</p>
    <p>工具：{{ review.payload.tools.map(tool => tool.name).join('、') }}</p>
    <p>第 {{ review.approval.calls + 1 }} / {{ review.approval.maxCalls }} 次 · 本次预留 ¥{{ amount(review.reservedMicroCny) }}<br />
      {{ live ? '估算已用' : '模拟已用' }} ¥{{ amount(review.approval.spentMicroCny) }} / ¥{{ amount(review.approval.budgetMicroCny) }}</p>
    <details><summary>查看完整拟发送请求</summary><pre>{{ JSON.stringify(review.payload, null, 2) }}</pre></details>
    <form method="dialog">
      <button class="cancel" autofocus>取消</button>
      <button class="primary" value="yes">{{ live ? '转到终端确认' : '仅确认本次' }}</button>
    </form>
  </dialog>
</template>

<style scoped>
dialog { color:var(--ink); width:min(490px, 92vw); border:1px solid var(--line); border-radius:14px; padding:24px; font-size:13px; line-height:1.6; overflow-wrap:anywhere }
.eyebrow { text-transform:none }
dialog::backdrop { background:#142c2470 }
h2 { margin:0; font-size:20px }
blockquote, pre { margin:10px 0; padding:12px; white-space:pre-wrap; background:var(--wash); border-radius:8px; max-height:28vh; overflow:auto }
summary { color:var(--green); cursor:pointer }
form { display:flex; justify-content:flex-end; gap:10px; margin-top:20px }
form button { white-space:nowrap }
form .primary { width:auto }
.cancel { border:1px solid var(--line); border-radius:8px; background:white; padding:9px 15px; cursor:pointer }
</style>
