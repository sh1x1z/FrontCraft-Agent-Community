<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'

type DocumentRow = { id: string; name: string; status: string; errorMessage: string | null }
export type RevisionPreview = {
  id: string; parentId: string | null; sourceDiff: string; documents: DocumentRow[]
  spec: { compactBelow: number; detail: { emphasizeFailure?: boolean }; statusLabels: Record<string, string> }
}
const props = defineProps<{ revision: RevisionPreview; busy: boolean; version: number; liveInstruction?: string; editLocked?: boolean }>()
const emit = defineEmits<{ edit: [instruction: string]; restore: [] }>()
const instruction = ref('让失败原因更醒目')
const name = ref('')
const status = ref('')
const page = ref(1)
const selectedId = ref('')
const wideScreen = window.matchMedia(`(min-width: ${props.revision.spec.compactBelow}px)`)
const wide = ref(wideScreen.matches)
const detailPanel = ref<HTMLElement | null>(null)
function updateLayout() { wide.value = wideScreen.matches }
wideScreen.addEventListener('change', updateLayout)
onUnmounted(() => wideScreen.removeEventListener('change', updateLayout))

function openDetail(id: string) {
  selectedId.value = id
  if (detailPanel.value instanceof HTMLDialogElement) detailPanel.value.showModal()
}

const pageSize = 10
const results = computed(() => props.revision.documents.filter(row =>
  (!status.value || row.status === status.value) && row.name.includes(name.value.trim())))
const pages = computed(() => Math.max(1, Math.ceil(results.value.length / pageSize)))
const rows = computed(() => results.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const selected = computed(() => rows.value.find(row => row.id === selectedId.value))
const emphasized = computed(() => props.revision.spec.detail.emphasizeFailure === true)
watch([name, status], () => { page.value = 1 })
watch(rows, current => {
  if (!current.some(row => row.id === selectedId.value)) selectedId.value = current[0]?.id ?? ''
}, { immediate: true })
</script>

<template>
  <section class="revision-preview">
    <div class="preview-heading">
      <div><p class="eyebrow">04 · 局部修改</p><h2>文档管理</h2></div>
      <span>版本 {{ version }} · 合成数据预览</span>
    </div>
    <div class="filters">
      <input v-model="name" type="search" aria-label="名称搜索" placeholder="搜索文档名称" />
      <select v-model="status" aria-label="状态筛选">
        <option value="">全部状态</option>
        <option v-for="(label, key) in revision.spec.statusLabels" :key="key" :value="key">{{ label }}</option>
      </select>
    </div>
    <div class="split-preview">
      <div>
        <button v-for="row in rows" :key="row.id" class="preview-row" :aria-pressed="row.id === selectedId" @click="openDetail(row.id)">
          <span>{{ row.name }}</span><small :class="{ failed: row.status === 'FAILED' }">{{ revision.spec.statusLabels[row.status] }}</small>
        </button>
        <p v-if="!rows.length">没有匹配的文档</p>
        <div class="page-controls">
          <span>共 {{ results.length }} 条</span>
          <button :disabled="page === 1" @click="page--">上一页</button>
          <span class="page-number">{{ page }} / {{ pages }}</span>
          <button :disabled="page === pages" @click="page++">下一页</button>
        </div>
      </div>
      <component v-if="selected" :is="wide ? 'aside' : 'dialog'" ref="detailPanel" class="preview-detail" aria-label="文档详情">
        <button v-if="!wide" class="close-detail" aria-label="关闭详情" @click="(detailPanel as HTMLDialogElement).close()">×</button>
        <p class="eyebrow">解析详情</p>
        <strong>{{ selected.name }}</strong>
        <p class="preview-id">文档 ID　{{ selected.id }}</p>
        <template v-if="selected.status === 'FAILED'">
          <h3>失败原因</h3>
          <p class="failure-reason" :class="{ emphasized: emphasized && !!selected.errorMessage }">{{ selected.errorMessage || '暂无失败详情' }}</p>
        </template>
        <p v-else>解析状态 · {{ revision.spec.statusLabels[selected.status] }}</p>
      </component>
    </div>
    <form @submit.prevent="!editLocked && emit('edit', liveInstruction ?? instruction.trim())">
      <label for="edit-instruction">修改要求</label>
      <p v-if="editLocked">真实验收未开启或已停发，仍可查看已保存版本。</p>
      <p v-else>当前仅支持突出失败原因。筛选、页码和选中文档保持不变。</p>
      <div class="actions">
        <input v-if="liveInstruction" id="edit-instruction" :value="liveInstruction" readonly />
        <input v-else id="edit-instruction" v-model="instruction" :disabled="editLocked || busy || emphasized" />
        <button type="submit" class="primary" :disabled="editLocked || busy || emphasized || (!liveInstruction && !instruction.trim())">{{ emphasized ? '已应用' : '应用修改' }}</button>
        <button v-if="revision.parentId" type="button" :disabled="busy" @click="emit('restore')">回退上一版</button>
      </div>
    </form>
    <div v-if="revision.parentId" class="changes">
      <p>版本 {{ version - 1 }} → {{ version }}　失败原因 · {{ emphasized ? '常规 → 强调' : '强调 → 常规' }}</p>
      <details><summary>查看源码差异</summary><pre>{{ revision.sourceDiff }}</pre></details>
    </div>
  </section>
</template>

<style scoped>
.revision-preview { margin-top:16px; padding:20px; background:white; border:1px solid var(--line); border-radius:12px; font-size:13px }
h2 { margin:0; font-size:19px }
h3 { font-size:12px; margin:18px 0 8px }
.preview-heading,.filters,.actions,.page-controls,.preview-row { display:flex; align-items:center; gap:10px }
.preview-heading,.preview-row { justify-content:space-between }
.preview-heading span,.page-controls,.preview-id,form p { font-size:12px; color:var(--muted) }
.filters { margin:18px 0 12px }
input,select,button { color:inherit; font:inherit; border:1px solid var(--line); background:white; border-radius:7px; padding:9px 12px; min-width:0 }
input { flex:1 }
button,summary { cursor:pointer }
button:disabled { opacity:.55; cursor:default }
.primary { background:var(--deep); color:white }
.split-preview { display:grid; grid-template-columns:minmax(0,1.2fr) minmax(0,1fr); gap:14px; align-items:start }
.preview-row { width:100%; border:none; border-bottom:1px solid var(--line); border-radius:0; text-align:left }
.preview-row span,.preview-detail { overflow-wrap:anywhere }
.preview-row[aria-pressed=true] { background:var(--mint); box-shadow:inset 3px 0 var(--green); font-weight:650 }
small { white-space:nowrap; color:var(--muted); font-weight:500 }
.failed { color:#a03933 }
.page-controls { margin-top:12px; flex-wrap:wrap }
.page-controls span:first-child { margin-right:auto }
.page-controls button { padding:5px 8px }
.preview-detail { padding:16px; border:1px solid var(--line); border-radius:9px }
dialog.preview-detail { position:fixed; inset:auto 12px 12px; width:auto; max-height:70vh; margin:0; color:var(--ink) }
dialog.preview-detail::backdrop { background:#10251e40 }
.close-detail { float:right; font-size:18px; padding:4px 10px }
.preview-detail strong { font-size:16px }
.failure-reason { margin:0; padding:12px; border:1px solid #f1dad6; border-radius:7px; background:#fff7f5; color:#91423c }
.failure-reason.emphasized { border-left:4px solid #b74840; background:#ffebe6; color:#812d25; font-size:16px; font-weight:700 }
form,.changes { border-top:1px solid var(--line); margin-top:18px; padding-top:16px }
label { font-weight:650 }
.changes { color:var(--green); font-size:12px }
.changes p { margin:0 0 10px }
pre { overflow:auto; max-height:240px; padding:12px; background:#f4f8f5; color:var(--ink) }
@media(max-width:1023px) {
  .split-preview { grid-template-columns:minmax(0,1fr) }
  .actions { flex-wrap:wrap }
  .actions input { flex-basis:100% }
  .actions button { width:auto }
}
</style>
