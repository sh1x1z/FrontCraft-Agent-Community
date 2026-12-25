import test from 'node:test'
import assert from 'node:assert/strict'
import { recoveryFor } from '../apps/workbench/src/errorRecovery.ts'

test('maps API error codes to bounded recovery actions', () => {
  assert.deepEqual(recoveryFor('conflict'), {
    action: 'repreview', label: '状态已变化，请重新读取当前版本',
  })
  assert.deepEqual(recoveryFor('usage_unknown'), {
    action: 'stop', label: '用量未知，已闭锁，不会自动重试',
  })
  assert.equal(recoveryFor('unknown-code'), undefined)
  assert.equal(recoveryFor(undefined), undefined)
})

test('recovery hints never authorize an automatic retry or save', () => {
  for (const code of ['not_found', 'conflict', 'usage_unknown', 'budget_exhausted',
    'invalid_request', 'unresolved_mapping', 'forbidden', 'internal_error']) {
    const hint = recoveryFor(code)
    assert.ok(hint)
    assert.notEqual(hint.action, 'retry')
    assert.notEqual(hint.action, 'save')
  }
})
