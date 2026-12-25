export type RecoveryAction = 'reload' | 'repreview' | 'edit' | 'stop' | 'fix-mapping' | 'reimport'

export type RecoveryHint = { action: RecoveryAction; label: string }

const recoveryHints: Record<string, RecoveryHint> = {
  not_found: { action: 'reimport', label: '资源已不存在，请重新加载任务' },
  conflict: { action: 'repreview', label: '状态已变化，请重新读取当前版本' },
  usage_unknown: { action: 'stop', label: '用量未知，已闭锁，不会自动重试' },
  budget_exhausted: { action: 'stop', label: '费用或模拟额度不足，当前请求已停止' },
  invalid_request: { action: 'edit', label: '请修改需求后重新提交' },
  unresolved_mapping: { action: 'fix-mapping', label: '请修正映射后重新校验' },
  forbidden: { action: 'reload', label: '仅允许本机同源访问，请刷新页面' },
  internal_error: { action: 'reload', label: '服务处理失败，请检查本地服务后重试' },
}

export function recoveryFor(code: string | undefined): RecoveryHint | undefined {
  return code ? recoveryHints[code] : undefined
}
