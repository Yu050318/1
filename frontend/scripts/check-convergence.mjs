/**
 * convergence.js 自检。
 *
 * 运行：node scripts/check-convergence.mjs
 *
 * 用例取真实后端（/api/chat/bayes）实测值，不是编造的：
 *   {E12,E11,E91}            → 命中 0，leading 0.578
 *   {E12,E11,E91,E13}        → 命中 1，leading 0.700
 *   {E2,¬E3,¬E4,¬E5}         → 命中 1，leading 0.900
 *   {F12/F11 被否决}          → 命中 0，leading 0.000
 *
 * 收敛口径（用户定版）：把握 ≥70% 才停；没有轮数上限，
 * 想提前收手由用户点「先看结论」。
 */
import {
  CONVERGE_LEADING,
  CONFIDENT_PERCENT,
  STALL_IMPROVE,
  STALL_ROUNDS,
  buildJudgement,
  shouldConverge,
} from '../src/utils/convergence.js'

let pass = 0
let fail = 0

function check(name, cond, extra = '') {
  if (cond) {
    pass += 1
    console.log(`  ✓ ${name}`)
  } else {
    fail += 1
    console.log(`  ✗ ${name}   ${extra}`)
  }
}

const P = (leading, remain) => ({
  prob: { leading_probability: leading, answers: [] },
  remainingQuestions: remain,
})

console.log('='.repeat(58))
console.log(`① 收敛判据（阈值 ${CONVERGE_LEADING} = 用户口径「至少 70% 才停」）`)
console.log('='.repeat(58))
check('阈值常量 = 0.70', CONVERGE_LEADING === 0.7, `实测 ${CONVERGE_LEADING}`)
check('「判断已定」底线 = 70%', CONFIDENT_PERCENT === 70, `实测 ${CONFIDENT_PERCENT}`)
check('E12+E11+E91（leading 0.578，未命中）→ 继续问',
  shouldConverge(P(0.578, 5)) === false)
check('E12+E11+E91+E13（leading 0.700，完整命中）→ 收敛',
  shouldConverge(P(0.7, 5)) === true)
check('E2+¬E3+¬E4+¬E5（leading 0.900，阶段成立）→ 收敛',
  shouldConverge(P(0.9, 3)) === true)
check('leading 只有 0.5 → 继续问（证据仍不足）',
  shouldConverge(P(0.5, 5)) === false)
// 用户实测踩过：35% 就收尾还标「判断已定」。这条锁死不许回退
check('把握 35% → 继续问（旧阈值 0.65 会在这里收尾，太早）',
  shouldConverge(P(0.35, 5)) === false)
check('把握 0.699 → 继续问（差一点也不过）',
  shouldConverge(P(0.699, 5)) === false)
check('阈值边界 0.70 恰好收敛', shouldConverge(P(CONVERGE_LEADING, 5)) === true)
// 概率是 Noisy-OR 口径：三条各差一项的规则 OR 合并也能到 72.5%，
// 那同样是「差不多了」，所以不再要求「必须有规则被完全满足」
check('没有规则全满足、但把握 ≥70%（部分满足 OR 合并）→ 收敛',
  shouldConverge(P(0.9, 5)) === true)

console.log()
console.log('='.repeat(58))
console.log('①b 答多少轮都不因「轮数」被拦（旧安全阀的坑：35% 就收尾）')
console.log('='.repeat(58))
const A = (leading) => ({
  prob: { leading_probability: leading, answers: [] },
  remainingQuestions: 30,
})
check('把握 35%、还剩 30 问 → 继续问（答了 12 项也不许收）',
  shouldConverge(A(0.35)) === false)
check('把握 57.8% → 继续问（未到 70%）', shouldConverge(A(0.578)) === false)
check('把握 69.9% → 继续问（差一点也不过）', shouldConverge(A(0.699)) === false)
check('把握 70% → 收敛', shouldConverge(A(0.7)) === true)
check('剩余问题为 0 → 收敛（候选问空了）',
  shouldConverge({ prob: { leading_probability: 0.2, answers: [] }, remainingQuestions: 0 }) === true)
check('入参不再含 answeredCount（已废弃轮数上限）',
  shouldConverge({ prob: { leading_probability: 0.35, answers: [] }, remainingQuestions: 5, answeredCount: 99 }) === false)

console.log()
console.log('='.repeat(58))
console.log(`①c 平台期判据（连续 ${STALL_ROUNDS} 轮提升 < ${STALL_IMPROVE} → 停）`)
console.log('='.repeat(58))
const S = (flat) => ({ prob: { leading_probability: 0.35, answers: [] }, remainingQuestions: 20, flatRounds: flat })
check('常量：提升阈值 0.05 / 轮数 3', STALL_IMPROVE === 0.05 && STALL_ROUNDS === 3)
// 实测：悲观用户走「外部供电与电源」，把握第 4 轮起卡在 35%，剩余问题反而 14→24
check('卡在 35%、连续 3 轮无提升 → 收敛（再问也提不上去）', shouldConverge(S(3)) === true)
check('卡在 35%、只连续 2 轮无提升 → 再给一轮机会', shouldConverge(S(2)) === false)
check('还没到平台期（0 轮）→ 继续问', shouldConverge(S(0)) === false)
check('已到 70% 优先判「判断已定」（哪怕刚有提升）',
  shouldConverge({ prob: { leading_probability: 0.7, answers: [] }, remainingQuestions: 20, flatRounds: 0 }) === true)
check('平台期不入参时默认 0 → 不因它收敛',
  shouldConverge({ prob: { leading_probability: 0.35, answers: [] }, remainingQuestions: 20 }) === false)

console.log()
console.log('='.repeat(58))
console.log('② 边界：没有可问的问题 / 没有概率数据')
console.log('='.repeat(58))
check('remain=0 → 收敛（没得问了）', shouldConverge(P(0.1, 0)) === true)
check('prob=null → 不收敛', shouldConverge({ prob: null, remainingQuestions: 3 }) === false)
check('空参数 → 收敛（remain=0）', shouldConverge({}) === true)
check('空参数传 undefined → 收敛', shouldConverge() === true)
check('prob 缺 leading 字段 → 不收敛', shouldConverge({
  prob: { answers: [] }, remainingQuestions: 2,
}) === false)
// 零证据时 leading 实测 ≈0.32，必须够不到阈值 —— 否则会凭空下结论
check('零证据（leading 0.32）→ 继续问，不凭空下结论',
  shouldConverge(P(0.3194, 5)) === false)

console.log()
console.log('='.repeat(58))
console.log('③ buildJudgement：只留有证据支持的，按概率画条')
console.log('='.repeat(58))
const REAL = {
  answers: [
    { fault_code: 'F51', fault: '候选：内存接触异常', strength: 'candidate',
      probability: 0.5775, matched_evidence: ['E91'], support_count: 2 },
    { fault_code: 'F4', fault: '阶段：显示链路异常', strength: 'stage',
      probability: 0.45, matched_evidence: ['E11'], support_count: 1 },
    { fault_code: 'F5', fault: '候选：自检或显示链路异常', strength: 'candidate',
      probability: 0.35, matched_evidence: ['E11', 'E12'], support_count: 1 },
    // 纯先验：一条证据都没支持 —— 必须被过滤掉
    { fault_code: 'F111', fault: '候选：USB集线器或供电链路异常', strength: 'candidate',
      probability: 0.3194, matched_evidence: [], support_count: 2 },
    { fault_code: 'F12', fault: '候选：电源线或其接触异常', strength: 'candidate',
      probability: 0.3194, matched_evidence: [], support_count: 2 },
  ],
}
const j = buildJudgement(REAL, 5)
check('零证据支持的结论被剔除', j.length === 3, `实测 ${j.length} 条`)
check('全部保留项都有 matched_evidence', j.every((x) => x.matched_evidence.length > 0))
check('不含 F111（纯先验）', !j.some((x) => x.fault_code === 'F111'))
check('不含 F12（纯先验）', !j.some((x) => x.fault_code === 'F12'))
check('首位是 F51', j[0].fault_code === 'F51')
check('百分比保留 1 位小数', j[0].percent === 57.8, `实测 ${j[0].percent}`)
check('条宽按绝对概率（57.75% → 58）', j[0].bar === 58, `实测 ${j[0].bar}`)
check('45% → 条宽 45', j[1].bar === 45, `实测 ${j[1].bar}`)
check('条宽不因排序拉伸（35% 仍是 35 不是 100）', j[2].bar === 35, `实测 ${j[2].bar}`)

const one = buildJudgement({
  answers: [{ fault_code: 'F1', fault: 'x', strength: 'stage',
              probability: 0.9, matched_evidence: ['E2'], support_count: 1 }],
}, 5)
check('单条也正常', one.length === 1 && one[0].percent === 90)

check('limit 生效', buildJudgement(REAL, 2).length === 2)
check('prob=null → 空数组', buildJudgement(null).length === 0)
check('answers 缺失 → 空数组', buildJudgement({}).length === 0)

console.log()
console.log('='.repeat(58))
console.log(`结果：${pass} 通过 / ${fail} 失败`)
console.log('='.repeat(58))
process.exit(fail ? 1 : 0)
