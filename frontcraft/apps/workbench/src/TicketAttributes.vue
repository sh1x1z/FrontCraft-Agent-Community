<script setup lang="ts">
import { copyLabels, displayOptions, type TicketAttributes } from './ticketDesigner'

const draft = defineModel<TicketAttributes>({ required: true })
defineProps<{ disabled: boolean; error: string; editing: boolean }>()
const emit = defineEmits<{ propose: []; reset: [] }>()
</script>

<template>
  <form class="attributes" aria-label="页面属性" @submit.prevent="emit('propose')">
    <h2>页面属性</h2>
    <p>{{ editing ? '属性草稿未提交。按属性生成提案将替换下方需求文本。' : '只修改展示效果，生成提案后再确认保存。' }}</p>
    <fieldset :disabled="disabled">
      <label v-for="(label, field) in copyLabels" :key="field">
        {{ label }}
        <input :value="draft[field]" maxlength="80" @input="draft = { ...draft, [field]: ($event.target as HTMLInputElement).value }">
      </label>
      <label>列表密度
        <select :value="draft.listDensity" @change="draft = { ...draft, listDensity: ($event.target as HTMLSelectElement).value as TicketAttributes['listDensity'] }">
          <option v-for="(label, value) in displayOptions.listDensity" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label>处理记录强调
        <select :value="draft.reasonEmphasis" @change="draft = { ...draft, reasonEmphasis: ($event.target as HTMLSelectElement).value as TicketAttributes['reasonEmphasis'] }">
          <option v-for="(label, value) in displayOptions.reasonEmphasis" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <p v-if="error" role="alert">{{ error }}</p>
      <div>
        <button class="primary" type="submit">按属性生成提案</button>
        <button type="button" class="reset" @click="emit('reset')">重置草稿</button>
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
.attributes { padding:16px; border:1px solid var(--line); border-radius:10px; background:var(--wash); min-width:0 }
h2 { font-size:17px; margin:0 }
p { font-size:12px; color:var(--muted); margin:6px 0 12px }
fieldset, label { display:grid; gap:6px; min-width:0; padding:0; margin:0; border:0; font-size:13px }
fieldset { gap:12px }
input, select { width:100%; min-width:0; border:1px solid #b8c9bf; border-radius:6px; background:white; color:var(--ink); padding:9px; font:inherit }
fieldset div { display:flex; flex-wrap:wrap; gap:8px }
.reset { background:transparent; color:var(--deep); border:0; cursor:pointer; font:inherit }
[role=alert] { color:#91423c }
@media(max-width:680px) {
  input, select, button { min-height:44px }
  .reset { width:100% }
}
</style>
