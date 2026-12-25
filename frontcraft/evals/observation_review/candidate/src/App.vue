<script setup lang="ts">
import { onMounted, ref } from 'vue'

type ObservationRequest = { id: string; target: string; phase: string }

const labels = new Map([['R', '待排期'], ['S', '已归档']])
const requests = ref<ObservationRequest[]>([])
const loading = ref(true)
const failed = ref(false)

function statusLabel(phase: string) {
  return labels.get(phase) ?? `未定义（${phase}）`
}

onMounted(async () => {
  try {
    const response = await fetch('/observation-requests')
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const payload: { requests: ObservationRequest[] } = await response.json()
    requests.value = payload.requests
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <main :aria-busy="loading">
    <p class="eyebrow">合成样例 · 离线评审</p>
    <h1>观测申请</h1>
    <p v-if="loading" role="status">加载中</p>
    <p v-else-if="failed" role="alert">无法加载观测申请</p>
    <table v-else aria-label="观测申请列表">
      <thead><tr><th scope="col">申请编号</th><th scope="col">目标</th><th scope="col">状态</th></tr></thead>
      <tbody>
        <tr v-for="request in requests" :key="request.id">
          <td>{{ request.id }}</td><td>{{ request.target }}</td><td>{{ statusLabel(request.phase) }}</td>
        </tr>
      </tbody>
    </table>
  </main>
</template>

<style>
body { margin: 0; background: #f4f6f9; color: #192a40; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 760px; margin: 48px auto; padding: 24px; }
.eyebrow { color: #45617e; }
table { width: 100%; border-collapse: collapse; background: white; }
th, td { border-bottom: 1px solid #d8e2ec; padding: 12px; text-align: left; }
</style>
