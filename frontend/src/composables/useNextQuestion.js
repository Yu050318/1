/**
 * useNextQuestion —— 「下一步问什么」的**模块级单例**。
 *
 * ## 为什么必须抽出来
 * 「一步步问」原先只长在右栏 ResultPanel 里。现在思考流同样是问答界面，
 * 两个界面如果各算各的，会出现「右栏问 E27、思考流问 E28」的分裂 ——
 * 用户答了一个，另一个还停在旧问题上。所以候选问题、跳过计数、
 * 收敛覆盖必须只有一份。
 *
 * 单例的做法：状态与计算属性定义在**模块顶层**（只执行一次），
 * useNextQuestion() 只是把它们取出来，不是每个组件各建一份。
 *
 * 依赖的 observed / result / probs / direction 都来自 store，
 * 天然是全局响应式的；本模块只负责在它们之上做推导。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import {
  direction,
  loading,
  observed,
  probs,
  result,
  setState,
  submit,
} from '../stores/workspace'
import { buildJudgement, shouldConverge, STALL_IMPROVE, STALL_ROUNDS } from '../utils/convergence'
import { rankFromRules, rankFromSteps, rankQuestions } from '../utils/nextStep'

/* ------------------------------------------------------------------ */
/* 单例状态                                                            */
/* ------------------------------------------------------------------ */
/** 用户点过「继续追问」—— 覆盖自动收敛。一旦点过就一直有效（用户明确要求继续） */
const userWantsMore = ref(false)

/**
 * 用户点过「先看结论」—— 主动收手。
 *
 * 为什么需要它：系统只在把握 ≥70% 或没有问题可问时自动停，
 * 低概率方向可能问很多轮。没有手动出口的话，用户只能一直答下去
 * （或把浮层关掉），想「先看现在的结论」却没有入口。
 */
const userWantsStop = ref(false)

/**
 * 本次结果**对应的观测快照** —— 排序要用它，而不是实时的 observed。
 * 否则用户点完「成立」的瞬间 observed 就变了，候选问题会先跳成另一条、
 * 等新结果回来再跳一次，出现闪烁。用快照则在新结果到达前稳定停在原问题上。
 */
const evAtResult = ref({})

/**
 * **最近一次问答**：用户刚回答了哪一项、答的什么。
 *
 * 思考流的日志现在按「问答记录」组织（问题 → 用户回答 → 规则检索 → 继续提问），
 * 而不是复述推理内部状态 —— 所以要知道每一段结果是由哪一问产生的。
 * 后端返回值里没有这个信息（它只认事实库），只能在前端回答的入口记一笔。
 *
 * 形如 { symbol, label, value }；手动点「开始推理」（没经过问答）时为 null，
 * 日志会退回「列出本次事实」的写法。
 */
const lastQA = ref(null)

/**
 * 已回答的问题总数 —— 问答推进的轮次计数。
 *
 * 思考流底栏要显示「已答 N 问」：原来那里写的是「第 N 段」，
 * 一个没有上下文的裸数字，用户看不出指第几次推理还是第几个问题。
 * 问答是这个浮层唯一在推进的动作，所以计问答数才有意义。
 *
 * 复位时机与 lastQA 一致（清空结果 / 换方向）。
 */
const answeredCount = ref(0)

/**
 * 每轮推理后的把握（leading）历史 —— 平台期判据的数据源。
 *
 * 为什么要攒历史：只有答完才知道这一问有没有用（同一问题答「成立」可能跳到 70%、
 * 答「不成立」则毫无变化），所以「再问还有没有收益」只能从**实际提升**里读。
 * 详见 utils/convergence.js 的 STALL_ROUNDS 注释（附 25 轮实测曲线）。
 */
const leadingHistory = ref([])

/* ------------------------------------------------------------------ */
/* 推导                                                                */
/* ------------------------------------------------------------------ */
/**
 * 当前方向内的现象编码集合。
 * 传给排序器做「方向内优先」—— 后端 near_misses 是**全局**的，
 * 实测不加这一层，在「外部供电与电源」方向里答第二问会跳到「磁盘SMART告警」。
 */
const preferCodes = computed(() =>
  direction.value?.codes?.length ? new Set(direction.value.codes) : null
)

/**
 * 候选问题。三个来源，按优先级：
 *   ① 后端 near_misses —— 有一次真实推理时最准
 *   ② 当前方向的规则表本地算 —— 类别方向。用户刚选定、手上一项证据都没有时的兜底。
 *   ③ 当前方向的检查单顺序 —— 阶段方向（F1~F4 没有规则表，只有 2~4 项检查项）
 */
const ranked = computed(() => {
  const fromResult = rankQuestions(result.value, evAtResult.value, {
    preferCodes: preferCodes.value,
  })
  if (fromResult.length) return fromResult
  const dir = direction.value
  if (dir?.rules?.length) return rankFromRules(dir.rules, observed)
  if (dir?.steps?.length) return rankFromSteps(dir.steps, observed)
  return []
})

/**
 * 当前该问的一个问题 —— **永远是排序后的第一个**。
 *
 * 没有「换一个问题」：ranked 已经按「答完最可能直接定性 → 结论类型 → 能同时
 * 推进几条 → 已有前提数」排好序，第一名就是最该问的那一项，让用户去挑
 * 只是把排序工作推回给人。想跳过只能靠真实回答（答了才会换下一项）。
 */
const next = computed(() => ranked.value[0] || null)

/** 「当前判断」—— 只展示有实际证据支持的结论 */
const judgement = computed(() => buildJudgement(probs.value, 5))

/**
 * 最近一次提升（百分点，可为负）+ 连续「没实质提升」的轮数。
 *
 * 实测（悲观用户走「外部供电与电源」）：把握从第 4 轮起卡在 35.0% 不动，
 * 剩余问题数反而从 14 涨到 24 —— 没有这条判据就是无限问答。
 * 反面：正常作答时每步提升 ≥10%，永远触发不到。
 */
const lastImprove = computed(() => {
  const h = leadingHistory.value
  if (h.length < 2) return null
  return Math.round((h[h.length - 1] - h[h.length - 2]) * 1000) / 10
})

const flatRounds = computed(() => {
  const h = leadingHistory.value
  let n = 0
  for (let i = h.length - 1; i > 0; i -= 1) {
    if (h[i] - h[i - 1] < STALL_IMPROVE) n += 1
    else break // 只数「最近这一段」连续停滞，中间有进展就清零
  }
  return n
})

// 每次拿到概率 → 记一笔把握，供平台期判据使用（保留最近 8 轮足够）
watch(probs, (p) => {
  if (!p || typeof p.leading_probability !== 'number') return
  const h = [...leadingHistory.value, p.leading_probability]
  leadingHistory.value = h.slice(-8)
})

/**
 * 该不该停止追问。判据见 utils/convergence.js：
 *   ① 没有可问的问题了
 *   ② **把握 ≥ 70%**（用户口径：概率到 70% 才算有说法）
 * 没有「问够 N 项就收尾」—— 那会让用户在 35% 就被打断（实测踩过）。
 * 想提前收手由用户点「先看结论」。
 */
const converged = computed(() =>
  shouldConverge({
    prob: probs.value,
    remainingQuestions: ranked.value.length,
    flatRounds: flatRounds.value,
  })
)

/** 实际生效的收敛态：自动收敛或用户主动收手，且用户没有要求继续 */
const stopped = computed(
  () => (converged.value || userWantsStop.value) && !userWantsMore.value
)

/** 收敛时引用的那条结论（用于「判断已定」的正文） */
const verdict = computed(() => judgement.value[0] || null)

/* ------------------------------------------------------------------ */
/* 复位                                                                */
/* ------------------------------------------------------------------ */
watch(result, (v) => {
  if (v) evAtResult.value = { ...observed }
  else {
    userWantsMore.value = false // 清空结果 → 收敛覆盖与手动收手都复位
    userWantsStop.value = false
    lastQA.value = null
    answeredCount.value = 0
    leadingHistory.value = []
  }
})

// 换了方向要复位收敛覆盖与上一轮问答 —— 否则新方向会沿用旧方向的收尾状态
watch(direction, () => {
  userWantsMore.value = false
  userWantsStop.value = false
  lastQA.value = null
  answeredCount.value = 0
  leadingHistory.value = []
})

/* ------------------------------------------------------------------ */
/* 动作                                                                */
/* ------------------------------------------------------------------ */
/**
 * 就地回答当前问题，然后**自动重新推理**（问答式推进）。
 *
 * 不自动弹开浮层（openStream:false）：
 *   · 在思考流里回答时，浮层本来就开着，传 false 不会把它关掉；
 *   · 在右栏回答时，用户此刻在看右栏，弹一个盖住右栏的浮层是打断。
 * 谁想进思考流问答，由「开始推理」或右栏的「思考流」按钮主动开启。
 */
async function answerNext(value) {
  const q = next.value
  if (!q || loading.value) return
  // 先记下这一问一答 —— 思考流的日志就是靠它把「结果」和「问题」对上号
  lastQA.value = { symbol: q.symbol, label: q.label || '', value }
  answeredCount.value += 1
  setState(q.symbol, value)
  try {
    await submit({ openStream: false })
  } catch (e) {
    ElMessage.error(e?.message || '推理失败')
  }
}

/** 用户明确要求继续追问（覆盖自动收敛 / 手动收手） */
function wantMore() {
  userWantsMore.value = true
  userWantsStop.value = false
  // 重置平台期起点：用户明确要继续，就再给满 STALL_ROUNDS 轮观察窗口，
  // 否则一点「继续追问」，flatRounds 还是满的，下一轮又被判成平台期
  leadingHistory.value = []
}

/** 用户主动收手，先看当前结论（与「继续追问」互为反向） */
function stopAsking() {
  userWantsStop.value = true
  userWantsMore.value = false
}

/* ------------------------------------------------------------------ */
export function useNextQuestion() {
  return {
    // 状态
    ranked,
    next,
    judgement,
    stopped,
    converged,
    verdict,
    userWantsMore,
    lastQA,
    answeredCount,
    loading,
    // 动作
    answerNext,
    wantMore,
    stopAsking,
    flatRounds,
    lastImprove,
  }
}
