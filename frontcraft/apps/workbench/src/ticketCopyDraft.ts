export const ticketCopyFields = ['title', 'description', 'reasonLabel'] as const
export type TicketCopyField = typeof ticketCopyFields[number]

const fieldLabels: Record<TicketCopyField, string> = {
  title: '标题',
  description: '页面说明',
  reasonLabel: '处理记录标签',
}

type CopyBase = { runId: string; revisionId: string; pageSpecVersionId?: string }
export type PendingCopy = CopyBase & { field: TicketCopyField; expiresAt: number }

function validBase(value: unknown): value is CopyBase {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Record<string, unknown>
  return typeof candidate.runId === 'string' && candidate.runId.length > 0
    && typeof candidate.revisionId === 'string' && candidate.revisionId.length > 0
    && (candidate.pageSpecVersionId === undefined || typeof candidate.pageSpecVersionId === 'string')
}

function validPending(value: unknown): value is PendingCopy {
  if (!value || typeof value !== 'object') return false
  const raw = value as Record<string, unknown>
  const keys = Object.keys(raw)
  const baseValid = validBase(raw)
  const fieldValue: unknown = raw['field']
  const expiryValue: unknown = raw['expiresAt']
  return keys.every(key => ['runId', 'revisionId', 'pageSpecVersionId', 'field', 'expiresAt'].includes(key))
    && baseValid
    && ticketCopyFields.includes(fieldValue as TicketCopyField)
    && typeof expiryValue === 'number' && Number.isFinite(expiryValue)
}

export function pendingCopy(opening: string, base: CopyBase, now: number): PendingCopy | undefined {
  if (!validBase(base) || !Number.isFinite(now)) return
  const match = /^请?(?:改一下|修改|把|将)?(标题|页面说明|说明|处理记录标签)(?:改为|改成|设为)?[。]?$/.exec(opening.trim())
  if (!match) return
  const field = match[1] === '说明' ? 'description' : ticketCopyFields.find(key => fieldLabels[key] === match[1])
  if (!field) return
  const { runId, revisionId, pageSpecVersionId } = base
  return { runId, revisionId, pageSpecVersionId, field, expiresAt: now + 5 * 60 * 1000 }
}

export function currentCopyField(pending: PendingCopy | undefined, base: CopyBase, now: number) {
  return recoverPendingCopy(pending, base, now)?.field
}

export function recoverPendingCopy(value: unknown, base: CopyBase, now: number): PendingCopy | undefined {
  if (!validBase(base) || !validPending(value) || !Number.isFinite(now) || value.expiresAt <= now) return
  if (value.runId !== base.runId || value.revisionId !== base.revisionId
      || value.pageSpecVersionId !== base.pageSpecVersionId) return
  return {
    runId: value.runId, revisionId: value.revisionId, pageSpecVersionId: value.pageSpecVersionId,
    field: value.field, expiresAt: value.expiresAt,
  }
}

const referenceLabels: Record<TicketCopyField, string[]> = {
  title: ['标题'], description: ['说明', '页面说明'], reasonLabel: ['标签', '处理记录标签'],
}

export function resolveCopyReference(input: string, field: TicketCopyField | undefined): string {
  if (!field || !ticketCopyFields.includes(field) || /[\u0000-\u001f\u007f-\u009f]/u.test(input)) return input
  // Requoting must not allow a value to close the draft and introduce another clause.
  const match = /^(标题|说明|页面说明|标签|处理记录标签)?那一项 *(?:用|改为|改成) *(?:「([^「」]+)」|“([^“”「」]+)”|"([^"「」]+)")。?$/u.exec(input.trim())
  if (!match || (match[1] && !referenceLabels[field].includes(match[1]))) return input
  const value = (match[2] ?? match[3] ?? match[4]).trim()
  if (!value || value.length > 80) return input
  return buildTicketCopyDraft(field, value)
}

export function buildTicketCopyDraft(field: string, rawValue: string): string {
  if (!ticketCopyFields.includes(field as TicketCopyField)) throw new Error('不支持的文案字段')
  const value = rawValue.trim()
  if (!value || value.length > 80 || /[\u0000-\u001f\u007f-\u009f]/u.test(value)) {
    throw new Error('无效的展示文案')
  }
  return `${fieldLabels[field as TicketCopyField]}改为「${value}」`
}
