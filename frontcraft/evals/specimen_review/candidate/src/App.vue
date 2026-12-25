<script setup lang="ts">
import { ref } from 'vue'

const samples = [
  { id: 'sample-01', name: '苔藓' },
  { id: 'sample-02', name: '树皮' },
  { id: 'sample-03', name: '砂粒' },
]
const selected = ref<(typeof samples)[number]>()
const state = ref<'loading' | 'ready' | 'temporary' | 'withdrawn' | 'error'>('loading')
const note = ref<string | null>(null)
let latestRequest = 0

async function select(sample: (typeof samples)[number]) {
  const request = ++latestRequest
  selected.value = sample
  state.value = 'loading'
  note.value = null
  try {
    const response = await fetch(`/specimens/${sample.id}`)
    if (!response.ok) {
      if (request === latestRequest) {
        state.value = response.status === 503 ? 'temporary' : response.status === 410 ? 'withdrawn' : 'error'
      }
      return
    }
    const detail: { id: string; note: string | null } = await response.json()
    if (request !== latestRequest) return
    if (detail.id !== sample.id) throw new Error('Unexpected sample ID')
    note.value = detail.note
    state.value = 'ready'
  } catch {
    if (request === latestRequest) state.value = 'error'
  }
}
</script>

<template>
  <main>
    <p>合成样例 · 离线评审</p>
    <h1>样本详情</h1>
    <div class="layout">
      <nav aria-label="样本列表">
        <button v-for="sample in samples" :key="sample.id" type="button"
                :aria-pressed="selected?.id === sample.id" @click="select(sample)">
          {{ sample.id }} · {{ sample.name }}
        </button>
      </nav>
      <section v-if="selected" aria-label="当前详情" :aria-busy="state === 'loading'">
        <h2>{{ selected.id }} · {{ selected.name }}</h2>
        <p v-if="state === 'loading'" role="status">加载中</p>
        <dl v-else-if="state === 'ready'"><dt>备注</dt><dd>{{ note ?? '未填写' }}</dd></dl>
        <p v-else-if="state === 'withdrawn'" role="status">已撤回</p>
        <p v-else role="alert">{{ state === 'temporary' ? '临时故障' : '无法加载样本' }}</p>
        <button v-if="state === 'temporary'" type="button" @click="select(selected)">重试</button>
      </section>
    </div>
  </main>
</template>

<style>
body { margin: 0; background: #f4f6f9; color: #192a40; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 760px; margin: 48px auto; padding: 24px; }
.layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); gap: 16px; }
nav { display: flex; flex-direction: column; gap: 8px; align-self: start; }
button { font: inherit; padding: 8px; }
button[aria-pressed="true"] { background: #dce8f8; }
section { min-height: 180px; background: white; padding: 16px; }
h2 { margin-top: 0; }
dd { margin: 4px 0 0; }
</style>
