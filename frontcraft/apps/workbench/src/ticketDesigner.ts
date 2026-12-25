import type { ExternalPageSpec } from './ExternalPreview.vue'
import { buildTicketCopyDraft, ticketCopyFields } from './ticketCopyDraft.ts'

export const copyLabels = { title: '标题', description: '页面说明', reasonLabel: '处理记录标签' }
export const displayOptions = {
  listDensity: { standard: '标准', compact: '紧凑' },
  reasonEmphasis: { normal: '普通', prominent: '突出' },
}

export function ticketAttributes(spec: ExternalPageSpec) {
  return {
    title: spec.page.title, description: spec.page.description, reasonLabel: spec.page.reasonLabel,
    listDensity: spec.presentation?.listDensity ?? 'standard' as const,
    reasonEmphasis: spec.presentation?.reasonEmphasis ?? 'normal' as const,
  }
}

export type TicketAttributes = ReturnType<typeof ticketAttributes>

export function compareVersions(current: ExternalPageSpec, historical: ExternalPageSpec) {
  const before = ticketAttributes(current)
  const after = ticketAttributes(historical)
  return [
    ...ticketCopyFields.map(field => ({ label: copyLabels[field], before: before[field], after: after[field] })),
    { label: '列表密度', before: displayOptions.listDensity[before.listDensity],
      after: displayOptions.listDensity[after.listDensity] },
    { label: '处理记录强调', before: displayOptions.reasonEmphasis[before.reasonEmphasis],
      after: displayOptions.reasonEmphasis[after.reasonEmphasis] },
  ]
}

export function displayChoices(instruction: string) {
  // Never replace a mixed requirement with a single clause.
  const match = /^请?(?:调整|修改|改一下)(列表密度|处理记录样式)。?$/u.exec(instruction.trim())
  if (!match) return []
  return match[1] === '列表密度'
    ? ['列表改为标准', '列表改为紧凑']
    : ['处理记录改为普通', '处理记录改为突出']
}

export function designerInstruction(base: ExternalPageSpec, draft: TicketAttributes): string {
  const original = ticketAttributes(base)
  const clauses: string[] = []
  for (const field of ticketCopyFields) {
    const value = draft[field].trim()
    if (value === original[field]) continue
    if (!value || draft[field].length > 80 || /[「」;；\u0000-\u001f\u007f-\u009f]/u.test(draft[field])) {
      throw new Error(copyLabels[field] + '需为 1–80 字的单行文案，不能包含直角引号或分号。')
    }
    clauses.push(buildTicketCopyDraft(field, value))
  }
  if (!Object.hasOwn(displayOptions.listDensity, draft.listDensity)
      || !Object.hasOwn(displayOptions.reasonEmphasis, draft.reasonEmphasis)) {
    throw new Error('请选择有效的展示设置。')
  }
  if (draft.listDensity !== original.listDensity) {
    clauses.push('列表改为' + displayOptions.listDensity[draft.listDensity])
  }
  if (draft.reasonEmphasis !== original.reasonEmphasis) {
    clauses.push('处理记录改为' + displayOptions.reasonEmphasis[draft.reasonEmphasis])
  }
  return clauses.join('；')
}
