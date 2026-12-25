<script setup lang="ts">
import { ref } from 'vue'
import revision from './revision.json'

const selected = ref(false)
const record = revision.record
</script>

<template>
  <main>
    <p>合成样例 · B 分栏</p>
    <h1>{{ revision.title }}</h1>
    <div class="columns">
      <section aria-label="记录列表">
        <h2>记录列表</h2>
        <button type="button" :aria-pressed="selected" @click="selected = true">{{ record.id }}</button>
        <p>结果：{{ record.result }}</p>
      </section>
      <section aria-label="记录详情">
        <h2>记录详情</h2>
        <template v-if="selected">
          <h3>{{ record.id }}</h3>
          <dl>
            <dt>结果</dt><dd aria-label="校准结果">{{ record.result }}</dd>
            <dt>参考值</dt><dd aria-label="校准参考值">{{ record.reference }}</dd>
          </dl>
        </template>
        <p v-else>请选择左侧记录。</p>
      </section>
    </div>
  </main>
</template>

<style>
body { margin: 0; background: #f4f6f9; color: #192a40; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 920px; margin: 36px auto; padding: 24px; }
.columns { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: 16px; }
section { min-height: 200px; padding: 16px; background: white; border: 1px solid #d8e2ec; border-radius: 8px; }
h2, h3 { margin: 0 0 12px; }
button { padding: 4px 8px; font: inherit; }
button[aria-pressed="true"] { background: #d7e8ff; border-color: #235f9e; }
dt { font-weight: 600; }
dd { margin: 4px 0 12px; }
</style>
