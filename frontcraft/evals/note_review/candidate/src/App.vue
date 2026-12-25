<script setup lang="ts">
import { onMounted, ref } from 'vue'

type Inspection = { id: string; name: string; status: 'PENDING_REVIEW' | 'COMPLETED'; note: string }

const status = ref('')
const page = ref(1)
const pageSize = 2
const total = ref(0)
const items = ref<Inspection[]>([])
const detail = ref<Inspection | null>(null)
const loading = ref(true)
const error = ref('')

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path)
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}

async function loadPage(nextPage: number) {
  loading.value = true
  error.value = ''
  detail.value = null
  try {
    const query = new URLSearchParams({ page: String(nextPage), limit: String(pageSize) })
    if (status.value) query.set('status', status.value)
    const payload = await getJson<{ items: Inspection[]; total: number }>(`/inspections?${query}`)
    items.value = payload.items
    total.value = payload.total
    page.value = nextPage
  } catch {
    error.value = '无法加载巡检列表'
  } finally {
    loading.value = false
  }
}

async function openRecord(id: string) {
  loading.value = true
  error.value = ''
  detail.value = null
  try {
    detail.value = await getJson<Inspection>(`/inspections/${id}`)
  } catch {
    error.value = '无法加载巡检详情'
  } finally {
    loading.value = false
  }
}

onMounted(() => loadPage(1))
</script>

<template>
  <main :aria-busy="loading">
    <p>合成样例 · B 分栏</p>
    <h1>巡检记录</h1>
    <div class="columns">
      <section aria-label="巡检列表">
        <h2>记录列表</h2>
        <label>状态
          <select v-model="status" :disabled="loading" @change="loadPage(1)">
            <option value="">全部</option>
            <option value="PENDING_REVIEW">待复核</option>
            <option value="COMPLETED">已完成</option>
          </select>
        </label>
        <ul aria-label="当前页记录">
          <li v-for="item in items" :key="item.id">
            <button type="button" :disabled="loading" :aria-pressed="detail?.id === item.id" @click="openRecord(item.id)">
              {{ item.id }} · {{ item.name }}
            </button>
            <p class="summary">{{ item.note }}</p>
          </li>
        </ul>
        <nav aria-label="巡检分页">
          <button type="button" :disabled="loading || page === 1" @click="loadPage(page - 1)">上一页</button>
          <span>第 <output aria-label="当前页">{{ page }}</output> 页，共 <output aria-label="巡检总数">{{ total }}</output> 条</span>
          <button type="button" :disabled="loading || page * pageSize >= total" @click="loadPage(page + 1)">下一页</button>
        </nav>
      </section>
      <section aria-label="巡检详情">
        <h2>记录详情</h2>
        <p v-if="loading" role="status">加载中</p>
        <p v-else-if="error" role="alert">{{ error }}</p>
        <template v-else-if="detail">
          <p><strong aria-label="详情编号">{{ detail.id }}</strong> · {{ detail.name }}</p>
          <h3>备注</h3>
          <p class="detail-note">{{ detail.note }}</p>
        </template>
        <p v-else>请选择左侧巡检记录。</p>
      </section>
    </div>
  </main>
</template>

<style>
body { margin: 0; background: #f4f6f9; color: #192a40; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 1080px; margin: 32px auto; padding: 24px; }
h1, h2, h3 { margin: 0 0 16px; }
.columns { display: grid; grid-template-columns: 360px minmax(0, 1fr); gap: 20px; }
section { background: white; border: 1px solid #d8e2ec; border-radius: 8px; padding: 16px; }
select, button { font: inherit; padding: 4px 8px; }
button[aria-pressed="true"] { background: #d7e8ff; border-color: #235f9e; }
ul { padding: 0; list-style: none; }
li { padding: 8px 0; border-bottom: 1px solid #d8e2ec; }
.summary { margin: 8px 0 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.detail-note { margin: 0; }
nav { display: flex; align-items: center; gap: 8px; }
</style>
