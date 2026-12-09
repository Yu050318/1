/**
 * nextStep.js —— 「下一步先测什么」的单问题选择器
 *
 * 纯函数、零 vue 依赖（可被 node 单独跑自检）。
 *
 * ## 为什么需要它
 * 一次推理平均产出 10~15 条「部分命中」，每条都只差 1~2 项证据。
 * 全部平铺 = 用户面对几十个并列选项，不知道从哪下手，观感就是「方向太多、要点的东西太多」。
 *
 * 本模块把所有缺口收敛成**一个问题**：答它最有可能**直接定性**，
 * 或者能**同时推进最多结论**。剩下的方向不丢，只是折叠起来。
 *
 * ## 排序（依次比较）
 *   ① 达成度 reach = (satisfied + 1) / required
 *      —— 回答之后这条结论的满足比例。= 1 表示「答完即命中」，最优先。
 *   ② 结论类型权重 typeWeight（越小越优先）
 *      可能的原因 → 定位支持 → 阶段 → 处置建议 → 排除支持 → 风险 → 纯边界
 *      （「风险」不能排在诊断类前面，理由见 RISK_WEIGHT 的注释）
 *   ③ 聚集度 count —— 该现象出现在多少条部分命中的缺口里。
 *      出现在 3 条结论的缺口里，答它一次能同时推进 3 条。
 *   ④ 已有前提数 sat —— 同分时优先「手头证据更多」的那条结论（更稳）。
 *
 * 关于 ① 的实测表现：`gap` 只有 1 项的规则 reach 恒为 1（req = sat + 1），
 * 有 2 项缺口的才是 2/3 这种真分数。所以 ① 的实际作用就是**把「答完即命中」
 * 的一步之遥排在有 2 项缺口的结论前面**，这是符合直觉的。
 *
 * 「边界」类（结论文本以「边界：」开头）排最后，但**不排除**：
 * 没有更好的选择时仍然给出，避免「下一步」区空着让用户无路可走。
 * 「风险：」前缀的结论文本虽然也归 boundary 强度，但那是安全提示（如电气危险），
 * 有真实行动价值，按定位支持同级对待。
 */

/** 结论强度 → 优先级权重（越小越优先） */
const TYPE_WEIGHT = {
  candidate: 0, // 可能的原因 —— 用户最想要的诊断方向
  locating: 1, // 指向具体部件
  stage: 2, // 机器卡在哪一步
  advice: 4, // 怎么处理
  exclusion: 5, // 可以先排除什么
  other: 6,
}

/**
 * 边界类里的「风险：」是安全提示，价值高于纯「边界：」，
 * 但**绝不能排在诊断方向前面**。
 *
 * 实测踩过：把风险提到与「定位支持」同级（=1）后，在「外部供电与电源」方向里
 * 答第二问，系统跳到 `E243 驱动器SMART健康告警`（风险：磁盘可靠性下降）、
 * `E569 普通维护准备打开PSU外壳检修`（风险：电源内部储能与市电危险）——
 * 这些规则的**前提是操作状态/安全条件**，不是故障症状，
 * 拿它们当「下一步测什么」问用户完全跑偏。
 * 所以沉到全部诊断类之后、纯「边界：」之前。
 */
const RISK_WEIGHT = 7
const BOUNDARY_WEIGHT = 9

/**
 * 「已知场景」类前提的文本特征。
 * 如 E170「本案例涉及Windows 10或11环境」、E1「本案例为台式计算机整机诊断」——
 * 它们是设备/环境的背景描述，用户一眼就知道，不是待观测的现象。
 * 知识库只把 E1 标成了 is_context，其余同类没标，所以在展示层兜一层。
 *
 * ⚠ 不能写成 /^本次/ —— E8「本次POST已完成」是**真实现象**，
 * 它只是恰好以「本次」开头，被误判会把最关键的自检结果沉到末位（实测踩过）。
 */
const BACKGROUND_RE = /^(本案例|本设备|本机|该机型)/

/**
 * 只有 E 类现象是「用户能去观测的」。
 * F 类前提是推理产出的结论 —— 用户没法「去测一下 F1 成不成立」。
 * 后端 `_near_misses` 已过滤（实测曾把 F1「阶段：疑似不上电」当问题问用户），
 * 这里再兜一层，防止任何来源的数据把 F 混进候选问题。
 */
const OBSERVABLE_RE = /^E\d+$/

function typeWeight(nm) {
  const strength = nm.strength || 'other'
  if (strength === 'boundary') {
    const text = String(nm.conclusion_text || nm.fault || '')
    return text.startsWith('风险') ? RISK_WEIGHT : BOUNDARY_WEIGHT
  }
  return TYPE_WEIGHT[strength] ?? TYPE_WEIGHT.other
}

/**
 * 把 near_misses 摊平成「候选问题」并按优先级排序。
 *
 * @param {object|null} result  后端 /api/chat/rule 的返回体
 * @param {object} observed     { code: true|false } 已标注现象（防御性过滤）
 * @param {object} [opts]
 * @param {boolean} [opts.cold=false] 冷启动排序（见 sortScored）——由 rankFromRules 内部使用
 * @param {Set<string>} [opts.preferCodes] 当前排查方向内的现象编码。
 *   传入后，方向内的现象优先 —— 否则实测会出现「在『外部供电与电源』方向里
 *   答第二问，系统跳到『磁盘SMART告警』」这种乱跳（后端 near_misses 是全局的）。
 * @returns {Array} 排序后的候选问题数组，每项：
 *   { symbol, label, want, count, bestReach, bestSat, hit, alsoUnlocks[] }
 *   hit = 答完后最可能直接命中的那条结论（near_miss 对象）
 */
export function rankQuestions(result, observed = {}, opts = {}) {
  const { cold = false, preferCodes = null } = opts
  const misses = result?.near_misses || []
  if (!misses.length) return []

  /* 1) 按缺口符号聚合 */
  const acc = new Map()
  for (const nm of misses) {
    for (const g of nm.gap || []) {
      const symbol = g?.symbol
      if (!symbol) continue
      if (!OBSERVABLE_RE.test(symbol)) continue // F 类是结论，问不了
      if (symbol in observed) continue // gap 理论上只含未观测，这里防御
      let rec = acc.get(symbol)
      if (!rec) {
        rec = { symbol, label: g.label || '', want: g.want, items: [] }
        acc.set(symbol, rec)
      }
      if (!rec.label && g.label) rec.label = g.label
      if (rec.want === undefined || rec.want === null) rec.want = g.want
      rec.items.push(nm)
    }
  }
  if (!acc.size) return []

  /* 2) 打分 */
  const scored = []
  for (const rec of acc.values()) {
    let bestReach = -1
    let bestWeight = 99
    let bestSat = 0
    let hit = null
    for (const nm of rec.items) {
      const required = nm.required_count || 1
      const satisfied = nm.satisfied_count || 0
      const reach = (satisfied + 1) / required
      const weight = typeWeight(nm)
      if (reach > bestReach || (reach === bestReach && weight < bestWeight)) {
        bestReach = reach
        bestWeight = weight
        bestSat = satisfied
        hit = nm
      }
    }
    scored.push({
      symbol: rec.symbol,
      label: rec.label,
      want: rec.want,
      count: rec.items.length,
      bestReach,
      bestSat,
      hit,
      alsoUnlocks: rec.items.filter((nm) => nm !== hit),
    })
  }

  /* 3) 排序 */
  return sortScored(scored, cold, preferCodes)
}

/**
 * 候选问题排序。
 *
 * @param {boolean} cold 冷启动（还没有任何观测）。
 *   此时每条规则的 gap 都等于它的**全部**前提，达成度 reach = 1/N 只反映「规则有多短」，
 *   不反映「答了有没有用」。所以冷启动改按**聚集度 count**（这一项出现在多少条规则的
 *   缺口里）排序 —— 等价于「先问最通用的那一项」。
 * @param {Set<string>|null} preferCodes 当前方向内的现象；命中者排前面（见 rankQuestions）
 */
function sortScored(scored, cold, preferCodes = null) {
  const pref = preferCodes ? (q) => (preferCodes.has(q.symbol) ? 0 : 1) : () => 0
  scored.sort((a, b) =>
    cold
      ? pref(a) - pref(b) ||
        b.count - a.count ||
        typeWeight(a.hit) - typeWeight(b.hit) ||
        b.bestReach - a.bestReach ||
        a.symbol.localeCompare(b.symbol, 'en')
      : b.bestReach - a.bestReach ||
        pref(a) - pref(b) ||
        typeWeight(a.hit) - typeWeight(b.hit) ||
        b.count - a.count ||
        b.bestSat - a.bestSat ||
        a.symbol.localeCompare(b.symbol, 'en')
  )
  return scored
}

/**
 * 从「方向」（分诊入口选定的类别）的规则表**本地**算出候选问题。
 *
 * ## 为什么需要它
 * 用户选定一个方向时手上是空的 —— 还没标注过任何现象。
 * 但 `near_misses` 是**推理产物**：没有观测就谈不上「差什么」，
 * 后端在零观测下不会给出任何近失结论。于是「下一步」区会是空的，
 * 用户只能回到那个 36 项的现象清单里逐个挑 —— 这正是要消除的行为。
 *
 * 所以这里把该方向的规则按 `near_miss` 的形状**本地**算一遍，够撑起第一个问题。
 * 等用户答完第一问、真跑了一次推理，就自动切换到后端的 near_misses（数据更全）。
 *
 * ## 排除两种规则
 *   · 前提里已经出现「已观测但**不满足** want」的 → 这条规则已被证伪，不是候选
 *   · gap 为空（前提全都标注过了）→ 它本就该由后端推理覆盖，不是「差一点」
 *
 * @param {Array} rules   形如 category.rules：
 *                        [{ id, conclusion, conclusion_text, strength?, requires:[{symbol,label,want}] }]
 * @param {object} observed  { code: true|false }
 * @returns {Array} 与 rankQuestions 同构的候选问题数组（已按冷启动规则排序）
 */
export function rankFromRules(rules, observed = {}) {
  if (!Array.isArray(rules) || !rules.length) return []

  const misses = []
  for (const r of rules) {
    const reqs = (r?.requires || []).filter((p) => p && p.symbol)
    if (!reqs.length) continue

    const gap = []
    let sat = 0
    let dead = false
    for (const p of reqs) {
      const sym = p.symbol
      if (sym in observed) {
        if (!!observed[sym] === !!p.want) sat += 1
        else {
          dead = true
          break
        }
      } else {
        gap.push({ symbol: sym, label: p.label || '', want: p.want })
      }
    }
    if (dead || !gap.length) continue

    /* 语义逻辑式（Rk: IF E… ∧ ¬E… ⇒ F…）—— 与后端 near_miss 的
       logic_expression 同形。类别方向的第一问在本地算，没有后端数据，
       这里按 requires 现场拼一份：want=false 的前提写成 ¬Ei，
       保证「选完类别还没推理」时语义式同样可见。 */
    const expr = `${r?.id || r?.rule_id || 'R?'}: IF ${reqs
      .map((p) => (p.want === false ? `¬${p.symbol}` : p.symbol))
      .join(' ∧ ')} ⇒ ${r?.conclusion || r?.conclusion_text || '?'}`

    misses.push({
      rule_id: r?.id || r?.rule_id,
      conclusion: r?.conclusion,
      conclusion_text: r?.conclusion_text || r?.conclusion,
      strength: r?.strength,
      required_count: reqs.length,
      satisfied_count: sat,
      gap,
      logic_expression: expr,
      verification_steps: r?.verification_steps,
    })
  }
  if (!misses.length) return []

  const list = rankQuestions({ near_misses: misses }, observed, { cold: true })

  /*
   * 把「场景/环境描述」类前提沉到最后。
   *
   * 如 E170「本案例涉及Windows 10或11环境」—— 它出现在 8 条规则的缺口里，
   * 按聚集度排必然第一。但它不是「待观测的现象」，而是用户一眼就知道的已知条件；
   * 真把它当第一问，用户会觉得「这还用问？」。
   * 不删除，只降权 —— 没有别的问题可问时它仍然是有效的起点。
   */
  const bg = (q) => BACKGROUND_RE.test(q.label || '')
  return [...list.filter((q) => !bg(q)), ...list.filter(bg)]
}

/**
 * 从「阶段检查单」算候选问题 —— 阶段方向专用。
 *
 * 阶段（F1~F4）没有 category.rules 那种规则表，它本身是一份
 * 「开机按顺序看这几件事」的检查单。所以这里**不排序**，
 * 直接沿用知识库作者编排的顺序（E2→E3→E4→E5）：第一项就是第一问，
 * 答完自动重新推理，之后的走向交给后端的 near_misses。
 *
 * @param {Array} steps    [{ symbol, label, want }]，取 triage.stages[].requires 的顺序
 * @param {object} observed
 * @returns {Array} 与 rankQuestions 同构；hit 恒为 null —— 检查项并不对应某条具体结论
 */
export function rankFromSteps(steps, observed = {}) {
  const out = []
  const seen = new Set()
  for (const s of steps || []) {
    const sym = s?.symbol
    if (!sym || seen.has(sym) || sym in observed) continue
    seen.add(sym)
    out.push({
      symbol: sym,
      label: s.label || '',
      want: s.want,
      count: 1,
      bestReach: 1,
      bestSat: 0,
      hit: null,
      alsoUnlocks: [],
    })
  }
  return out
}

/**
 * 取当前最该问的那一个问题。
 * @param {number} skip  已经被「换个问题」跳过的个数（从排序后的第 skip 个开始取）
 * @returns {object|null} 单个候选问题；没有再返回 null
 */
export function pickNextQuestion(result, observed = {}, skip = 0) {
  const list = rankQuestions(result, observed)
  if (!list.length) return null
  return list[Math.min(skip, list.length - 1)]
}
