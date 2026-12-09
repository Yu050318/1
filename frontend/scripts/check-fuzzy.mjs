/**
 * 现象模糊搜索的自检脚本（需后端已在 8000 端口运行）。
 *     node scripts/check-fuzzy.mjs
 *
 * 它拉取真实知识库现象，验证 utils/fuzzy.js 的各档匹配 + 高亮切片。
 * 后端同名逻辑的断言在 backend/kb_v2/test_kb.py 的 T9 组。
 */
import { buildIndex, search, highlightSegments, tokenize } from '../src/utils/fuzzy.js'

const res = await fetch('http://127.0.0.1:8000/api/knowledge/symbols?kind=E')
const data = await res.json()
const items = (data.items || []).filter((s) => s.kind === 'E' && !s.is_context)
const index = buildIndex(items)
console.log(`索引 ${index.length} 条现象\n`)

let pass = 0
let fail = 0
function check(name, cond, extra) {
  if (cond) {
    pass += 1
    console.log(`  PASS  ${name}`)
  } else {
    fail += 1
    console.log(`  FAIL  ${name}  ${extra === undefined ? '' : JSON.stringify(extra)}`)
  }
}
function top(q, n = 5) {
  return search(index, q, n)
}
function show(q, n = 5) {
  const r = top(q, n)
  console.log(`查询「${q}」→ ${r.length} 条`)
  for (const x of r) console.log(`    ${x.code}  ${x.label}${x._fuzzy ? '   [模糊]' : ''}`)
  return r
}

console.log('--- ① 精确编码 ---')
{
  const r = top('E91', 3)
  check('E91 精确命中且排第一', r.length > 0 && r[0].code === 'E91', r.map((x) => x.code))
}
{
  const r = top('e91', 3)
  check('小写 e91 等价', r.length > 0 && r[0].code === 'E91', r.map((x) => x.code))
}
console.log('--- ② 编码前缀 ---')
{
  const r = top('E9', 8)
  const allPrefix = r.length > 0 && r.every((x) => x.code.toLowerCase().startsWith('e9'))
  check('E9 只返回 E9x 前缀族', allPrefix, r.map((x) => x.code))
}
{
  const r = top('9', 8)
  check('裸数字 9 不触发编码前缀', r.every((x) => !x.code.toLowerCase().startsWith('e9')), r.map((x) => x.code))
}
console.log('--- ③ 子串（非模糊）---')
{
  const r = show('风扇', 6)
  check('“风扇”全部命中含该子串', r.length > 0 && r.every((x) => x.label.includes('风扇')))
  check('“风扇”不算模糊命中', r.every((x) => x._fuzzy === false))
  check('“风扇”有高亮位置', r[0]._marks.length > 0, r[0]._marks)
}
console.log('--- ④ 多词 AND ---')
{
  const r = show('风扇 转', 6)
  check('“风扇 转”两词都需命中', r.length > 0 && r.every((x) => x.label.includes('风扇') && x.label.includes('转')), r.map((x) => x.label))
}
{
  const r = top('风扇 显卡 蓝屏', 6)
  check('互斥三词返回空', r.length === 0, r.map((x) => x.label))
}
console.log('--- ⑤ 乱序全含（真·模糊）---')
{
  const r = show('扇风', 6)
  check('“扇风”能命中“风扇”类标签', r.length > 0 && r.every((x) => x.label.includes('风') && x.label.includes('扇')))
  check('“扇风”标记为模糊', r.every((x) => x._fuzzy === true))
}
console.log('--- ⑥ 保序跳字（子序列）---')
{
  const r = show('内识', 6)
  check('“内识”命中“内存识别…”(跳字)', r.length > 0 && r.every((x) => x.label.includes('内') && x.label.includes('识')))
  check('跳字标记为模糊', r.every((x) => x._fuzzy === true))
}
console.log('--- ⑦ 错字容错 ---')
{
  const target = items.find((s) => s.label.includes('稳定性') && s.label.includes('内存')) || items.find((s) => s.label.includes('稳定性'))
  console.log(`  基准标签：${target ? target.label : '(未找到)'}`)
  if (target) {
    const typo = target.label.replace('性', '姓')
    const r = top(typo, 10)
    check(`错字「${typo}」能召回原标签`, r.some((x) => x.code === target.code), r.map((x) => x.label))
  }
  const t3 = items.find((s) => s.label.length >= 4 && s.label.includes('风扇'))
  if (t3) {
    const token = t3.label.slice(0, 3)
    const broken = token.charAt(0) + 'X' + token.slice(2)
    const r = top(broken, 12)
    check(`三字词错 1 字「${broken}」能召回「${t3.label}」`, r.some((x) => x.code === t3.code), r.map((x) => x.label))
  }
}
console.log('--- ⑦b 二字词不做错字容错（避免噪音）---')
{
  const r = top('内识', 6)
  check('“内识”结果必须真含这两个字', r.every((x) => x.label.includes('内') && x.label.includes('识')), r.map((x) => x.label))
}
console.log('--- ⑧ 边界 ---')
{
  check('空查询返回空', search(index, '', 10).length === 0)
  check('纯空白返回空', search(index, '   ', 10).length === 0)
  check('标点被归一化抹掉', search(index, '风-扇', 5).length > 0, search(index, '风-扇', 5).length)
  const segs = highlightSegments('散热风扇转速异常', [2, 3])
  check('高亮切片正确', segs.length === 3 && segs[1].on === true && segs[1].text === '风扇', segs)
  check('tokenize 支持中文顿号', tokenize('风扇、内存').length === 2, tokenize('风扇、内存'))
}
console.log(`\n结果：${pass} 通过 / ${fail} 失败`)
process.exit(fail ? 1 : 0)
