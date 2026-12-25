import test from 'node:test'
import assert from 'node:assert/strict'
import { buildTicketCopyDraft, pendingCopy, currentCopyField, recoverPendingCopy, resolveCopyReference } from '../apps/workbench/src/ticketCopyDraft.ts'

test('resolves a complete matching follow-up and preserves explicit instructions', () => {
  for (const [field, input, expected] of [
    ['reasonLabel', '标签那一项用「后续行动」', '处理记录标签改为「后续行动」'],
    ['description', '说明那一项改为“交接记录”。', '页面说明改为「交接记录」'],
    ['title', '那一项用"夜班"', '标题改为「夜班」'],
  ]) {
    assert.equal(resolveCopyReference(input, field), expected)
    assert.equal(resolveCopyReference(input, undefined), input)
  }
  const explicit = '标题改为「新的标题」'
  assert.equal(resolveCopyReference(explicit, 'reasonLabel'), explicit)
})

test('never extracts part of a conflicting, oversized or mixed request', () => {
  for (const input of [
    '标题那一项用「甲」', '那一项用「」', '那一项用「  」', '那一项用「甲」；增加一列',
    '那一项用「甲」；标题改为「乙」', '那一项用“甲」；标题改为「乙”', '那一项用「甲\n乙」',
    '那一项用「甲\u007f」', '那一项用「' + '长'.repeat(81) + '」', '那一项用甲',
  ]) assert.equal(resolveCopyReference(input, 'reasonLabel'), input)
})

const base = {runId: 'run-1', revisionId: 'rev-1', pageSpecVersionId: 'version-1'}

test('captures only a single missing copy field without the previous instruction', () => {
  for (const [opening, field] of [
    ['修改处理记录标签', 'reasonLabel'], ['改一下标题', 'title'], ['请把页面说明改成', 'description'],
  ]) {
    assert.deepEqual(pendingCopy(opening, base, 100), {...base, field, expiresAt: 300100})
  }
  for (const opening of ['修改', '修改列表密度', '标题改为「不变」', '标题和说明', '修改标题；修改说明',
    '标题改为「甲」；标题改为「乙」', '页面说明和标题，有一个要改成「接班」，还没定。']) {
    assert.equal(pendingCopy(opening, base, 100), undefined)
  }
})

test('a pending field expires at five minutes or on a different run, revision or version', () => {
  const pending = pendingCopy('修改标题', {...base, extra: 'do not retain'}, 100)
  assert.deepEqual(pending, {...base, field: 'title', expiresAt: 300100})
  assert.equal(currentCopyField(pending, base, 300099), 'title')
  assert.equal(currentCopyField(pending, base, 300100), undefined)
  assert.equal(currentCopyField(undefined, base, 100), undefined)
  for (const key of Object.keys(base)) {
    assert.equal(currentCopyField(pending, {...base, [key]: 'changed'}, 101), undefined)
  }
})

test('recovery accepts only the bounded local pending shape and current base', () => {
  const pending = pendingCopy('修改标题', base, 100)
  assert.deepEqual(recoverPendingCopy(pending, base, 101), pending)
  for (const invalid of [
    {...pending, previousInstruction: '不要外发'},
    {...pending, field: 'layout'},
    {...pending, expiresAt: '300100'},
    {...pending, runId: 'run-2'},
    {...pending, contract: {secret: true}},
    {field: 'title', expiresAt: 300100},
  ]) {
    assert.equal(recoverPendingCopy(invalid, base, 101), undefined)
  }
  assert.equal(recoverPendingCopy(pending, base, 300100), undefined)
  assert.equal(resolveCopyReference('那一项用「新标题」', 'layout'), '那一项用「新标题」')
})

test('builds deterministic drafts for the three approved copy fields', () => {
  assert.equal(buildTicketCopyDraft('title', '晨班交接'), '标题改为「晨班交接」')
  assert.equal(buildTicketCopyDraft('description', '优先跟进临期事项'), '页面说明改为「优先跟进临期事项」')
  assert.equal(buildTicketCopyDraft('reasonLabel', '后续行动'), '处理记录标签改为「后续行动」')
})

test('trims surrounding whitespace before building a draft', () => {
  assert.equal(buildTicketCopyDraft('reasonLabel', '  后续行动  '), '处理记录标签改为「后续行动」')
})

test('rejects unsupported fields and invalid copy values', () => {
  for (const [field, value] of [
    ['', '值'],
    ['layout', '值'],
    ['title', ''],
    ['title', '   '],
    ['title', 'x'.repeat(81)],
    ['title', '一行\n二行'],
    ['title', 'DEL\u007f'],
    ['title', 'C1\u0085'],
  ]) {
    assert.throws(() => buildTicketCopyDraft(field, value), /无效|不支持/)
  }
})
