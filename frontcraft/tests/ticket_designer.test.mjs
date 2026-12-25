import test from 'node:test'
import assert from 'node:assert/strict'
import { compareVersions, designerInstruction, displayChoices, ticketAttributes } from '../apps/workbench/src/ticketDesigner.ts'

test('display choices require one unambiguous field', () => {
  assert.deepEqual(displayChoices('请调整列表密度。'), ['列表改为标准', '列表改为紧凑'])
  assert.deepEqual(displayChoices('修改处理记录样式'), ['处理记录改为普通', '处理记录改为突出'])
  assert.deepEqual(displayChoices('标题改为「甲」；调整列表密度'), [])
  assert.deepEqual(displayChoices('调整列表密度，删除工单'), [])
})

const base = {page: {title:'原版', description:'说明', reasonLabel:'记录'}}
const initial = ticketAttributes(base)

test('version comparison resolves omitted defaults without modifying either version', () => {
  const current = {...base, presentation:{listDensity:'compact', reasonEmphasis:'prominent'}}
  const rows = compareVersions(current, base)
  assert.equal(rows.length, 5)
  assert.deepEqual(rows.filter(row => row.before !== row.after), [
    {label:'列表密度', before:'紧凑', after:'标准'},
    {label:'处理记录强调', before:'突出', after:'普通'},
  ])
  assert.deepEqual(ticketAttributes(base), initial)
  assert.equal(current.presentation.listDensity, 'compact')
})

test('only changed attributes become a bounded instruction', () => {
  assert.equal(designerInstruction(base, initial), '')
  assert.equal(designerInstruction(base, {...initial, title:'早，晚', description:'交接', reasonLabel:'详情',
    listDensity:'compact', reasonEmphasis:'prominent'}),
    '标题改为「早，晚」；页面说明改为「交接」；处理记录标签改为「详情」；列表改为紧凑；处理记录改为突出')
  assert.equal(designerInstruction({...base, presentation:{listDensity:'compact', reasonEmphasis:'prominent'}}, initial),
    '列表改为标准；处理记录改为普通')
})

test('invalid literal or display values do not generate a partial proposal', () => {
  for (const title of ['', '  ', '甲」；列表改为紧凑；标题改为「乙', '甲;乙', '甲\n', '甲'.repeat(81)]) {
    assert.throws(() => designerInstruction(base, {...initial, title, listDensity:'compact'}))
  }
  assert.throws(() => designerInstruction(base, {...initial, reasonEmphasis:'other'}))
})
