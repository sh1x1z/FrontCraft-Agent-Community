<script setup lang="ts">
import { onMounted, ref } from 'vue'

type Exhibit = { id: string; name: string; hall: 'A' | 'B' }

const hall = ref('')
const page = ref(1)
const pageSize = 2
const total = ref(0)
const items = ref<Exhibit[]>([])
const loading = ref(true)
const failed = ref(false)

async function load(nextPage: number, requestHall: string) {
  loading.value = true
  failed.value = false
  try {
    const params = new URLSearchParams({ page: String(nextPage), limit: String(pageSize) })
    if (requestHall) params.set('hall', requestHall)
    const response = await fetch(`/exhibits?${params}`)
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const payload: { items: Exhibit[]; total: number } = await response.json()
    items.value = payload.items
    total.value = payload.total
    page.value = nextPage
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

function next() {
  void load(page.value + 1, hall.value)
}

onMounted(() => load(1, hall.value))
</script>

<template>
  <main :aria-busy="loading">
    <p>合成样例 · 离线评审</p>
    <h1>展品目录</h1>
    <label>展区
      <select v-model="hall" :disabled="loading" @change="load(1, hall)">
        <option value="">全部展区</option>
        <option value="A">展区 A</option>
        <option value="B">展区 B</option>
      </select>
    </label>
    <p v-if="loading" role="status">加载中</p>
    <p v-else-if="failed" role="alert">无法加载展品</p>
    <template v-else>
      <table aria-label="展品列表">
        <thead><tr><th scope="col">展品编号</th><th scope="col">展品名称</th></tr></thead>
        <tbody>
          <tr v-for="item in items" :key="item.id"><td>{{ item.id }}</td><td>{{ item.name }}</td></tr>
        </tbody>
      </table>
      <nav aria-label="展品分页">
        <button type="button" :disabled="page === 1" @click="load(page - 1, hall)">上一页</button>
        <span>第 <output aria-label="当前页">{{ page }}</output> 页，共 <output aria-label="展品总数">{{ total }}</output> 条</span>
        <button type="button" :disabled="page * pageSize >= total" @click="next">下一页</button>
      </nav>
    </template>
  </main>
</template>

<style>
body { margin: 0; background: #f4f6f9; color: #192a40; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 760px; margin: 48px auto; padding: 24px; }
select, button { font: inherit; padding: 4px 8px; }
table { width: 100%; margin: 16px 0; border-collapse: collapse; background: white; }
th, td { border-bottom: 1px solid #d8e2ec; padding: 12px; text-align: left; }
nav { display: flex; align-items: center; gap: 12px; }
</style>
