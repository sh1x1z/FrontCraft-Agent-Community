import { compareVersions } from './ticketDesigner'
import type { ExternalPageSpec } from './ExternalPreview.vue'
import type { ModelProposal } from './ExternalContract.vue'

export type LiveResult = ModelProposal & {
  mode: 'ticket-live'; runId: string; approvalId: string; baseId: string | null; versionId: string | null
}

export function matchesResult(value: unknown, binding: {
  runId: string; approvalId: string; id: string; baseId: string | null
}, base: ExternalPageSpec): value is LiveResult {
  const result = value as LiveResult | null
  if (!result || result.mode !== 'ticket-live' || result.runId !== binding.runId
      || result.approvalId !== binding.approvalId || result.requestId !== binding.id
      || result.baseId !== binding.baseId || result.versionId !== null || !Array.isArray(result.changes)
      || !Number.isInteger(result.usage?.inputTokens) || result.usage.inputTokens < 0
      || !Number.isInteger(result.usage.outputTokens) || result.usage.outputTokens < 0) return false
  if (result.status === 'ready') {
    if (!result.spec?.page || result.changeReview?.changeCount !== result.changes.length) return false
    const expected = compareVersions(base, result.spec).filter(item => item.before !== item.after)
    if (expected.length !== result.changes.length || !expected.every(item => result.changes.some(change =>
      change?.label === item.label && change.before === item.before && change.after === item.after))) return false
    return Boolean(result.changes.length && result.review?.mode === 'ticket-live'
      && result.review.confirmation && result.review.baseRevisionId && result.question === null)
  }
  return !result.spec && !result.review && !result.changes.length && (
    (result.status === 'clarification_required' && typeof result.question === 'string' && result.question.trim() !== '')
    || (result.status === 'rejected' && result.question === null))
}
