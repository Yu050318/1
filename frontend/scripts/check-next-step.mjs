/**
 * 「下一步该问什么」选择器回归自检
 *
 * 验证 utils/nextStep.js 的排序契约（纯函数，直接 node 跑，无需 esbuild）：
 *   1. 空输入 → [] / null，不抛
 *   2. 达成度：单缺口（答完即命中）排在 2 缺口前面
 *   3. 类型权重：可能的原因 > 风险(安全) > 定位 > 阶段 > … > 边界
 *   4. 聚集度：同分时，出现在更多条结论缺口里的符号优先
 *   5. 已标注的符号被过滤（防御 gap 里混入已观测项）
 *   6. 非法 gap 项（无 symbol）被跳过
 *   7. skip 越界回落到最后一项，不返回 undefined
 *   8. 输出稳定（同输入两次结果一致）
 *   9. label / want / alsoUnlocks 传递正确
 *  10. 缺 required_count 时不产生 NaN
 *
 * 跑法：
 *   node scripts/check-next-step.mjs
 */
import { pickNextQuestion, rankFromRules, rankFromSteps, rankQuestions } from '../src/utils/nextStep.js'

let pass = 0
let fail = 0

function check(name, cond, extra = '') {
  if (cond) {
    pass += 1
    console.log(`  ✓ ${name}`)
  } else {
    fail += 1
    console.log(`  ✗ ${name}${extra ? `   → ${extra}` : ''}`)
  }
}

/** 造一条 near_miss（字段名与后端 /api/chat/rule 返回体一致） */
function nm(rule_id, strength, conclusion_text, satisfied, required, gaps) {
  return {
    rule_id,
    strength,
    conclusion_text,
    satisfied_count: satisfied,
    required_count: required,
    gap: gaps.map((g) => ({
      symbol: g[0],
      label: g[1],
      want: g[2] === undefined ? true : g[2],
      is_new: false,
    })),
  }
}

/* ------------------------------------------------------------------ */
console.log('\n① 空输入')
check('null → []', rankQuestions(null).length === 0)
check('{} → []', rankQuestions({}).length === 0)
check('near_misses 空数组 → []', rankQuestions({ near_misses: [] }).length === 0)
check('pickNextQuestion(null) → null', pickNextQuestion(null) === null)
check('pickNextQuestion({ near_misses: [] }) → null', pickNextQuestion({ near_misses: [] }) === null)

/* ------------------------------------------------------------------ */
/* 真实数据形状（观测 E12+E11+E91 的实测返回，截取代表性 6 条）          */
const REAL = {
  near_misses: [
    nm('R5', 'candidate', '候选：自检或显示链路异常', 3, 4, [['E13', 'POST状态未知']]),
    nm('R4', 'stage', '阶段：显示链路异常', 2, 3, [['E10', '已确认操作系统正在运行']]),
    nm('R44', 'candidate', '候选：CPU插座接触异常', 2, 3, [['E92', 'CPU插座触点弯曲或异物']]),
    nm('R53', 'candidate', '候选：内存接触异常', 2, 3, [['E113', '断电检查发现内存未完全插入']]),
    nm('R108', 'boundary', '风险：磁盘可靠性下降', 1, 2, [['E243', 'SMART 健康度异常']]),
    nm('R6', 'boundary', '边界：蜂鸣证据不可用', 1, 3, [
      ['E14', '听到蜂鸣'],
      ['E15', '本机安装蜂鸣器'],
    ]),
    nm('R8', 'boundary', '边界：正常自检轮询', 2, 3, [['E18', '机箱风扇周期性转动']]),
  ],
}

console.log('\n② 达成度：单缺口（答完即命中）排在 2 缺口之前')
{
  const r = rankQuestions(REAL)
  const e14 = r.find((x) => x.symbol === 'E14')
  check('E14（R6 有 2 项缺口）reach < 1', e14.bestReach < 1, `reach=${e14 && e14.bestReach}`)
  // 2 缺口的是 E14 / E15（同属 R6），它们并列垫底
  const tail = r.slice(-2).map((x) => x.symbol).sort()
  check('最后两位是 E14 / E15', tail.join(',') === 'E14,E15', tail.join(','))
  check(
    '其余所有项 reach === 1',
    r.slice(0, -2).every((x) => x.bestReach === 1),
    r.slice(0, -2).map((x) => `${x.symbol}:${x.bestReach}`).join(' ')
  )
  const e13 = r.find((x) => x.symbol === 'E13')
  check('E13（R5 单缺口）reach === 1', e13.bestReach === 1)
}

console.log('\n③ 类型权重：可能的原因 优先于 风险 优先于 阶段 优先于 纯边界')
{
  const r = rankQuestions(REAL)
  const order = r.map((x) => x.symbol)
  check('首位是可能的原因（候选）', r[0].hit.strength === 'candidate', `首位=${r[0].symbol}`)
  const iE243 = order.indexOf('E243') // 风险：→ 权重 7（实测后从 1 调高）
  const iE10 = order.indexOf('E10') // 阶段 → 权重 2
  const iE18 = order.indexOf('E18') // 边界：→ 权重 9
  check('候选（E13）排在风险（E243）之前', order.indexOf('E13') < iE243)
  /*
   * 风险类**故意排在诊断类之后**（RISK_WEIGHT 1 → 7）。
   * 依据：真机实测把风险与「定位支持」同级时，在「外部供电与电源」方向里
   * 答第二问会跳到 E243（磁盘SMART）/ E569（准备打开PSU外壳）——
   * 风险规则的前提是操作状态与安全条件，不是故障症状，不该当「下一步测什么」。
   */
  check('阶段（E10）排在风险（E243）之前（风险沉到诊断类之后）', iE10 < iE243,
    `${iE10} < ${iE243}`)
  check('阶段（E10）排在纯边界（E18）之前', iE10 < iE18, `${iE10} < ${iE18}`)
  check(
    'E18 之后只剩 2 缺口项（即它是单缺口项里的最后一个）',
    r.slice(iE18 + 1).every((x) => x.bestReach < 1),
    r.slice(iE18 + 1).map((x) => x.symbol).join(',')
  )
}

console.log('\n③b 黄金顺序（真实数据的完整排序，回归基准）')
{
  const got = rankQuestions(REAL).map((x) => x.symbol).join(',')
  // 2026-10-12：E243（风险）从 E10 之前移到之后 —— 风险类不再抢诊断方向的位置
  const want = 'E13,E113,E92,E10,E243,E18,E14,E15'
  check('顺序与基准一致', got === want, `\n      实际 ${got}\n      期望 ${want}`)
}

console.log('\n④ 聚集度：同分时出现在更多条结论缺口里的优先')
{
  const data = {
    near_misses: [
      nm('A1', 'candidate', '候选：甲', 1, 2, [['E100', '共享现象']]),
      nm('A2', 'candidate', '候选：乙', 1, 2, [['E100', '共享现象']]),
      nm('A3', 'candidate', '候选：丙', 1, 2, [['E100', '共享现象']]),
      nm('B1', 'candidate', '候选：丁', 1, 2, [['E200', '独占现象']]),
    ],
  }
  const r = rankQuestions(data)
  check('E100 的 count === 3', r.find((x) => x.symbol === 'E100').count === 3)
  check('E100 排在 E200 之前', r[0].symbol === 'E100', `首位=${r[0].symbol}`)
  check('E100 的 alsoUnlocks 有 2 条', r[0].alsoUnlocks.length === 2)
  check('E200 的 alsoUnlocks 为 0 条', r.find((x) => x.symbol === 'E200').alsoUnlocks.length === 0)
}

console.log('\n⑤ 已标注的符号被过滤')
{
  const r = rankQuestions(REAL, { E13: true })
  check('observed 里的 E13 不出现在候选问题里', !r.some((x) => x.symbol === 'E13'))
  check('others 仍在', r.some((x) => x.symbol === 'E92'))
  check('标记为不成立(false)的同样被过滤', !rankQuestions(REAL, { E13: false }).some((x) => x.symbol === 'E13'))
}

console.log('\n⑥ 非法 gap 项被跳过（不抛异常）')
{
  const data = {
    near_misses: [
      { rule_id: 'X', strength: 'candidate', conclusion_text: '候选：x', satisfied_count: 1, required_count: 2, gap: [null, {}, { symbol: '' }, { symbol: 'E9', label: 'OK', want: true }] },
      { rule_id: 'Y', strength: 'candidate', conclusion_text: '候选：y' }, // 没有 gap 字段
    ],
  }
  let ok = true
  let r = []
  try {
    r = rankQuestions(data)
  } catch (e) {
    ok = false
  }
  check('不抛异常', ok)
  check('只剩合法的那一项', r.length === 1 && r[0].symbol === 'E9', `len=${r.length}`)
}

console.log('\n⑦ skip 越界回落')
{
  const r = rankQuestions(REAL)
  const last = pickNextQuestion(REAL, {}, 999)
  check('skip=999 返回最后一项', last.symbol === r[r.length - 1].symbol, `${last.symbol}`)
  check('skip=0 返回第一项', pickNextQuestion(REAL, {}, 0).symbol === r[0].symbol)
  check('不返回 undefined', !!last)
}

console.log('\n⑧ 输出稳定')
{
  const a = rankQuestions(REAL).map((x) => x.symbol).join(',')
  const b = rankQuestions(REAL).map((x) => x.symbol).join(',')
  check('两次调用顺序一致', a === b, `${a} vs ${b}`)
  console.log(`    顺序：${a}`)
}

console.log('\n⑨ label / want 传递')
{
  const data = {
    near_misses: [nm('Z', 'candidate', '候选：z', 1, 2, [['E7', '某种现象', false]])],
  }
  const q = pickNextQuestion(data)
  check('label 透传', q.label === '某种现象', q.label)
  check('want=false 透传', q.want === false, String(q.want))
  check('hit 指向该条结论', q.hit.rule_id === 'Z')
}

console.log('\n⑩ 缺 required_count 不产生 NaN')
{
  const data = {
    near_misses: [
      { rule_id: 'N', strength: 'candidate', conclusion_text: '候选：n', gap: [{ symbol: 'E5', label: 'x', want: true }] },
    ],
  }
  const q = pickNextQuestion(data)
  check('bestReach 是有限数', Number.isFinite(q.bestReach), String(q.bestReach))
}

/* ------------------------------------------------------------------ */
console.log('\n⑪ rankFromRules：从「方向」的规则表本地算第一问')
{
  /** 造一条 category.rules 项 */
  const rule = (id, text, strength, reqs) => ({
    id,
    conclusion: 'F' + id,
    conclusion_text: text,
    strength,
    requires: reqs.map((p) => ({
      symbol: p[0],
      label: p[1],
      want: p[2] === undefined ? true : p[2],
    })),
  })

  const DIR = [
    rule('R1', '候选：电源路径异常', 'candidate', [
      ['E2', '按下电源按钮无反应'],
      ['E3', '主机指示灯亮'],
    ]),
    rule('R2', '候选：UPS 输出异常', 'candidate', [
      ['E2', '按下电源按钮无反应'],
      ['E27', '主机经UPS或插排供电'],
      ['E28', '直插墙插后恢复'],
    ]),
    rule('R3', '候选：主板启动控制异常', 'candidate', [
      ['E2', '按下电源按钮无反应'],
      ['E54', '主板待机灯正常亮'],
    ]),
    rule('R4', '边界：正常自检轮询', 'boundary', [
      ['E18', '机箱风扇周期性转动'],
      ['E8', '本次POST已完成', false],
    ]),
    rule('R5', '候选：整机场景异常', 'candidate', [
      ['E1', '本案例为台式计算机整机诊断'],
      ['E30', '电源线已插紧'],
    ]),
  ]

  check('空数组 → []', rankFromRules([]).length === 0)
  check('undefined → []', rankFromRules(undefined).length === 0)
  check('null → []', rankFromRules(null).length === 0)

  const r0 = rankFromRules(DIR)
  check('无观测时能给出候选问题', r0.length > 0)
  check('E2 的聚集度 count === 3', r0.find((x) => x.symbol === 'E2').count === 3)
  check('冷启动按聚集度排序 → 首位是 E2', r0[0].symbol === 'E2', `首位=${r0[0].symbol}`)
  check('required_count 等于前提条数', r0.find((x) => x.symbol === 'E2').hit.required_count === 2)
  check(
    '「本案例…」这类背景前提沉到末位',
    r0[r0.length - 1].symbol === 'E1',
    `末位=${r0[r0.length - 1].symbol}`
  )
  check('want=false 前提被带上（E8）', r0.find((x) => x.symbol === 'E8').want === false)

  const r1 = rankFromRules(DIR, { E2: true })
  check('已观测的前提不再出现在候选里', !r1.some((x) => x.symbol === 'E2'))
  check('satisfied_count 计入已满足前提', r1.find((x) => x.symbol === 'E3').hit.satisfied_count === 1)
  check('required_count 不因观测而变', r1.find((x) => x.symbol === 'E3').hit.required_count === 2)

  const r2 = rankFromRules(DIR, { E2: false })
  check('「已观测但不满足 want」证伪整条规则', !r2.some((x) => x.symbol === 'E3'))
  check('未受影响的规则仍在', r2.some((x) => x.symbol === 'E18'))

  const r3 = rankFromRules(DIR, { E18: true, E8: false })
  check('前提全部满足的规则不再是候选', !r3.some((x) => x.symbol === 'E18'))

  const r4 = rankFromRules(DIR, { E8: true })
  check('want=false 前提被观测为 true → 规则证伪', !r4.some((x) => x.symbol === 'E18'))

  let ok = true
  let r5 = []
  try {
    r5 = rankFromRules([{ id: 'X', conclusion_text: '候选：x' }, null, { id: 'Y', requires: [] }])
  } catch (e) {
    ok = false
  }
  check('缺 requires / null 项不抛异常', ok)
  check('缺 requires / null 项被跳过', r5.length === 0)
}

console.log('\n⑫ rankFromSteps：阶段检查单按编排顺序给出第一问')
{
  const steps = [
    { symbol: 'E2', label: '按下机箱电源按钮无反应', want: true },
    { symbol: 'E3', label: '主机指示灯亮', want: true },
    { symbol: 'E4', label: '主机风扇有启动迹象', want: true },
    { symbol: 'E5', label: '仅显示器不亮', want: true },
  ]
  const r = rankFromSteps(steps)
  check('按原顺序返回（不重排）', r.map((x) => x.symbol).join(',') === 'E2,E3,E4,E5')
  check('第一问是检查单第一项', r[0].symbol === 'E2')
  check('hit 为 null（不对应某条结论）', r[0].hit === null)
  check('label / want 透传', r[0].label === '按下机箱电源按钮无反应' && r[0].want === true)

  const r2 = rankFromSteps(steps, { E2: true })
  check('已观测的检查项被跳过', r2[0].symbol === 'E3', `首位=${r2[0].symbol}`)
  check('其余顺序保持', r2.map((x) => x.symbol).join(',') === 'E3,E4,E5')

  check('空数组 → []', rankFromSteps([]).length === 0)
  check('undefined → []', rankFromSteps(undefined).length === 0)
  check('非法项被跳过', rankFromSteps([null, {}, { symbol: '' }]).length === 0)
  check('重复符号只出现一次', rankFromSteps([{ symbol: 'E9' }, { symbol: 'E9' }]).length === 1)
}

console.log('\n⑬ 只问可观测的 E 类：F 类（推理结论）不得进入候选')
{
  const data = {
    near_misses: [
      nm('X1', 'candidate', '候选：甲', 1, 2, [['F1', '阶段：疑似不上电']]),
      nm('X2', 'candidate', '候选：乙', 1, 2, [['E100', '某个真现象']]),
    ],
  }
  const r = rankQuestions(data)
  // 实测踩过：链式规则的 F 前提进了缺口，把「F1 阶段：疑似不上电」当问题问用户
  check('F1 被过滤掉', !r.some((x) => x.symbol === 'F1'), r.map((x) => x.symbol).join(','))
  check('E100 保留', r.some((x) => x.symbol === 'E100'))
  check('只剩 1 个候选', r.length === 1, `实测 ${r.length}`)
}

console.log('\n⑭ preferCodes：当前方向内的现象优先（防「答着答着跳到别的方向」）')
{
  const data = {
    near_misses: [
      nm('X1', 'candidate', '候选：甲', 1, 2, [['E900', '方向外的现象']]),
      nm('X2', 'candidate', '候选：乙', 1, 2, [['E901', '方向内的现象']]),
    ],
  }
  const rIn = rankQuestions(data, {}, { preferCodes: new Set(['E901']) })
  check('方向内的排第一', rIn[0].symbol === 'E901', rIn.map((x) => x.symbol).join(','))
  const rOut = rankQuestions(data, {}, { preferCodes: new Set(['E900']) })
  check('标记另一个为方向内则它优先', rOut[0].symbol === 'E900', rOut.map((x) => x.symbol).join(','))
  const rNone = rankQuestions(data)
  check('不传 preferCodes 不报错且保留全部', rNone.length === 2)
  const rEmpty = rankQuestions(data, {}, { preferCodes: new Set() })
  check('空 Set 等价于不偏好', rEmpty.length === 2)
}

console.log(`\n${'='.repeat(52)}`)
console.log(`通过 ${pass} 项，失败 ${fail} 项`)
console.log('='.repeat(52))
process.exit(fail ? 1 : 0)
