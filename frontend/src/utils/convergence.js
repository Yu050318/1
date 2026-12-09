/**
 * 收敛判断：什么时候该停止追问？
 *
 * ## 背景
 * 「下一步」是问答式推进 —— 答完一问自动重推，再给下一问。它没有终点：
 * 理论上可以一直问到把 283 条规则的相关现象全确认一遍。用户反馈
 * 「可以一直点成立/不成立……而不是一直在问我」。这个模块给出停止条件。
 *
 * ## 阈值怎么来的（实测，不是拍脑袋）
 * 用真实后端跑了 5 组观测，看 bayes 接口的 leading / margin：
 *
 *   观测                     命中  leading  margin
 *   E12+E11+E91               0     0.578    0.128
 *   E12+E11+E91+E13           1     0.700    0.122
 *   E91+E42+E43               1     0.700    0.122
 *   E2+¬E3+¬E4+¬E5            1     0.900    0.323
 *   （F12/F11 被否决）         0     0.000    0.000
 *
 * 结论：
 *   · **margin 不能当判据** —— 266 个结论里总有几个先验高的并列，
 *     即使某条规则被完全满足，margin 也只有 0.12 左右。
 *   · **leading 才是信号** —— 默认规则置信度下，candidate 全满足 = 0.70，
 *     stage 全满足 = 0.90。所以 leading ≥ 0.65 意味着「至少有一条完整的
 *     候选规则已经成立」，也就是「已经有说法了」。
 *
 * 因此：**有结论被触发（fired）且 leading 达到「规则全满足」量级 → 收敛**。
 * 另外没有任何可问的问题时自然收敛。
 */

/**
 * 停止追问的把握阈值。
 *
 * 实测标定：默认规则置信度下 candidate 全满足 = 0.70，stage 全满足 = 0.90。
 * 0.70 是用户给的底线 ——「起码得到 70% 的概率才能停」。
 * （早先取 0.65，实测会出现 35% 就收尾、还标成「判断已定」的情况，太早。）
 */
export const CONVERGE_LEADING = 0.7

/**
 * 「判断已定」的最低把握（百分比）。
 * 与停止阈值同源：把握到不了 70% 就不说「判断已定」，
 * 只说「先到这里 · 把握还不够高，可继续追问」——
 * 收敛（不再自动问）与可信（能下结论）是两件事，措辞必须分开。
 */
export const CONFIDENT_PERCENT = 70

/**
 * 「平台期」判据 —— 连续多少轮「没有实质提升」就停止追问。
 *
 * ## 为什么必须有它（实测，不是拍脑袋）
 * 悲观用户（每题都答「不成立」）走「外部供电与电源」方向的实测曲线：
 *
 *   轮次    把握      剩余问题
 *   1      31.9%       14
 *   4      35.0%       16      ← 从这里开始卡死
 *   8      35.0%       20
 *   15     35.0%       24
 *   25     35.0%       23      ← 25 轮过去了，一动不动
 *
 * 两个结论：
 *   · 概率会**平台化**：这个方向靠剩下的证据永远上不到 70%；
 *   · 「问空自然结束」不成立 —— 剩余问题数不减反增（14→24），
 *     因为每答一个「不成立」，新的缺口又冒出来。没有本条判据就是**无限问答**。
 *
 * ## 为什么用「实测提升」而不是「结构预判」
 * 只有答完才知道这一问有没有用：同一个问题答「成立」可能让把握跳到 70%，
 * 答「不成立」则毫无变化。系统无法预判用户的回答，所以只能看**实际发生过的提升**。
 * 反过来说，正常作答时（31.9→46.4→57.8→70，每步 ≥10%）永远不会触发这条，
 * 不会把「正在逼近 70%」的问答误停。
 */
export const STALL_IMPROVE = 0.05

/** 连续几轮提升 < STALL_IMPROVE 判定为平台期（3 轮 ≈ 答了 4 项，不至于一上来就停） */
export const STALL_ROUNDS = 3

/**
 * 是否应该停止追问。
 *
 * 判据三条：
 *   ① 没有可问的问题了
 *   ② **把握 ≥ CONVERGE_LEADING（70%）** —— 用户口径：概率到 70% 才算有说法
 *   ③ **平台期**：连续 STALL_ROUNDS 轮提升 < STALL_IMPROVE（见上方实测说明）
 *
 * ## 为什么没有「问够 N 项就收尾」
 * 曾有 answeredCount ≥ 5 的安全阀，实测危害很大：它排在概率判据前触发，
 * 于是 35% 就收尾，用户反馈「明明还能继续答却不让答了」。
 * 现在替成 ③ —— 同样能终止无意义的问答，但停的是「问不出东西了」而不是「问够次数了」。
 *
 * ② 不要求「有规则被完全满足」：概率是 Noisy-OR 口径，
 * 三条各差一项的规则 OR 合并也能到 72.5%，那同样是「差不多了」。
 * 零证据时 leading 只有 0.32 上下，达不到阈值，不会凭空下结论。
 *
 * @param {object}   o
 * @param {object}   o.prob               /api/chat/bayes 的返回体
 * @param {number}   o.remainingQuestions 还能问的问题数（ranked.length）
 * @param {number}   o.flatRounds         最近连续「没实质提升」的轮数（由 useNextQuestion 统计）
 * @returns {boolean}
 */
export function shouldConverge({ prob, remainingQuestions = 0, flatRounds = 0 } = {}) {
  // 没有可问的了 —— 不收敛也没得问
  if (remainingQuestions === 0) return true
  // 平台期 —— 再问也提不上去（实测：35% 平线上能空转 20 多轮）
  if (flatRounds >= STALL_ROUNDS) return true
  if (!prob) return false
  return (prob.leading_probability || 0) >= CONVERGE_LEADING
}

/**
 * 给「当前判断」区挑出值得展示的结论。
 *
 * 只保留**已被实际证据支持**的（matched_evidence 非空）——
 * 零证据支持的条目纯粹由先验推导而来（如「两条前提都未观测」的规则
 * 也能算出 0.32），列出来只会让概率区变成噪音，还会误导用户
 * 以为系统凭空有了结论。
 *
 * @param {object} prob     /api/chat/bayes 返回体
 * @param {number} limit    最多几条
 */
export function buildJudgement(prob, limit = 5) {
  const answers = prob?.answers || []
  return answers
    .filter((a) => (a.matched_evidence || []).length > 0)
    .slice(0, limit)
    .map((a) => ({
      ...a,
      percent: Math.round((a.probability || 0) * 1000) / 10,
      // 条形宽度：不做 min-max 拉伸，直接按绝对概率 —— 拉伸会让 3% 显得像 60%
      bar: Math.max(2, Math.round((a.probability || 0) * 100)),
    }))
}
