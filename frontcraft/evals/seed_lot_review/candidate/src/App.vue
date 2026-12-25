<script setup lang="ts">
import { onMounted, ref } from 'vue'

type Lot = { lotNo: string; cultivar: string; quantity: number }
type LotDetail = Lot & { storage: { cabinet: string } }

const lots = ref<Lot[]>([])
const selected = ref('')
const detail = ref<LotDetail | null>(null)
const loading = ref(true)
const listError = ref(false)
const detailMessage = ref('')

async function loadLots() {
  try {
    const response = await fetch('/seed-lots')
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const body: { payload: { lots: Lot[] } } = await response.json()
    lots.value = body.payload.lots
  } catch {
    listError.value = true
  } finally {
    loading.value = false
  }
}

async function openLot(lotNo: string) {
  selected.value = lotNo
  detail.value = null
  detailMessage.value = ''
  loading.value = true
  try {
    const response = await fetch(`/seed-lots/${encodeURIComponent(lotNo)}`)
    if (response.status === 404) {
      detailMessage.value = '批次不存在'
      return
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    detail.value = await response.json()
  } catch {
    detailMessage.value = '无法加载批次详情'
  } finally {
    loading.value = false
  }
}

onMounted(loadLots)
</script>

<template>
  <main :aria-busy="loading">
    <p>合成样例 · B 分栏</p>
    <h1>种子批次</h1>
    <div class="columns">
      <section aria-label="批次列表">
        <h2>批次列表</h2>
        <table v-if="lots.length" aria-label="种子批次列表">
          <thead><tr><th scope="col">批次号</th><th scope="col">品种</th><th scope="col">库存（粒）</th></tr></thead>
          <tbody>
            <tr v-for="lot in lots" :key="lot.lotNo">
              <td><button type="button" :aria-pressed="selected === lot.lotNo" :disabled="loading"
                          @click="openLot(lot.lotNo)">{{ lot.lotNo }}</button></td>
              <td>{{ lot.cultivar }}</td>
              <td>{{ lot.quantity }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else-if="loading" role="status">加载中</p>
        <p v-else-if="listError" role="alert">无法加载批次列表</p>
        <p v-else role="status">暂无种子批次</p>
      </section>
      <section aria-label="批次详情">
        <h2>批次详情</h2>
        <p v-if="loading && selected" role="status">加载中</p>
        <p v-else-if="detailMessage" role="alert">{{ detailMessage }}</p>
        <template v-else-if="detail">
          <h3>{{ detail.lotNo }} · {{ detail.cultivar }}</h3>
          <dl><dt>保存位置</dt><dd>{{ detail.storage.cabinet }}</dd></dl>
        </template>
        <p v-else>请选择左侧批次。</p>
      </section>
    </div>
  </main>
</template>

<style>
body { margin: 0; background: #f4f6f9; color: #192a40; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 1000px; margin: 32px auto; padding: 24px; }
.columns { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: 16px; }
section { min-height: 200px; padding: 16px; background: white; border: 1px solid #d8e2ec; border-radius: 8px; }
h2, h3 { margin: 0 0 12px; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 8px; border-bottom: 1px solid #d8e2ec; text-align: left; }
button { padding: 4px 8px; font: inherit; }
button[aria-pressed="true"] { background: #d7e8ff; border-color: #235f9e; }
dd { margin: 4px 0 0; }
</style>
