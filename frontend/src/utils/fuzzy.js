/**
 * fuzzy.js —— 现象搜索的模糊匹配内核
 *
 * 纯函数、零依赖（不 import vue），因此可以直接被单测 / node 脚本调用。
 *
 * 匹配分档（强 → 弱，命中任意一档即算匹配）：
 *   1. 编码完全相同          E91 / e91          —— 1000
 *   2. 编码前缀              "E9" → E91、E92…   ——  880  （仅当输入以字母开头）
 *   3. 标签前缀              "风扇" → 「风扇不转」——  820
 *   4. 标签子串              "风扇" → 「散热风扇转速异常」—— 700 - 位置罚分
 *   5. 标签子序列（保序跳字）"内识" → 「内存识别…」——  430 - 跳字罚分
 *   6. 标签乱序全含          "扇风" → 「散热风扇…」——  300 - 跨度罚分
 *   7. 容许 1 个错字          "内存稳定姓" → 「内存稳定性」—— 240（token ≥ 3 字才开）
 *
 * 多词（空格 / 逗号 / 顿号 / 分号 分隔）按 AND 语义：每个词都必须匹配上。
 *
 * 两个刻意的设计：
 *   · 编码前缀只在输入以 e/f 开头时生效 —— 否则输入 "1" 会命中 E1 全家。
 *   · 第 4 档（子串）不算「模糊」；第 5~7 档才算，UI 据此打「模糊」标记，
 *     避免用户看到结果却不知道它为什么被搜出来。
 */

/** 归一化时要抹掉的分隔符（含全角空格与各类中英文标点） */
const SEPARATOR_CHARS =
  " \t\r\n\u3000-_/\\|·、,，。.;；:：!！?？~^*+=()（）[]【】{}《》<>\"'`“”‘’…"

function isSeparator(ch) {
  return SEPARATOR_CHARS.indexOf(ch) >= 0
}

/**
 * 归一化：小写 + 去分隔符。
 * 同时返回 map —— 归一化后第 i 个字符在原串中的下标，
 * 用于把匹配位置映射回原标签，做高亮切片。
 */
export function normalize(input) {
  const lower = String(input == null ? "" : input).toLowerCase()
  const chars = []
  const map = []
  for (let i = 0; i < lower.length; i++) {
    const ch = lower.charAt(i)
    if (isSeparator(ch)) continue
    chars.push(ch)
    map.push(i)
  }
  return { text: chars.join(""), map }
}

/** 把查询串切成词。空查询返回 []。 */
export function tokenize(query) {
  return String(query == null ? "" : query)
    .split(/[\s\u3000,，、;；|]+/)
    .map((part) => normalize(part).text)
    .filter((t) => t.length > 0)
}

function range(start, length) {
  const out = []
  for (let i = 0; i < length; i++) out.push(start + i)
  return out
}

/** 保序子序列匹配，返回各字符位置；不匹配返回 null */
function subsequencePositions(needle, hay) {
  const pos = []
  let i = 0
  for (let j = 0; j < hay.length && i < needle.length; j++) {
    if (hay.charAt(j) === needle.charAt(i)) {
      pos.push(j)
      i += 1
    }
  }
  return i === needle.length ? pos : null
}

/** 乱序全含：每个字符都要在 hay 里找到独占的一个位置 */
function positionsOfChars(needle, hay) {
  const used = new Set()
  const pos = []
  for (const ch of needle) {
    let found = -1
    for (let j = 0; j < hay.length; j++) {
      if (!used.has(j) && hay.charAt(j) === ch) {
        found = j
        break
      }
    }
    if (found < 0) return null
    used.add(found)
    pos.push(found)
  }
  return pos
}

/** 编辑距离是否 <= max（带行最小值剪枝，超限立即返回 false） */
function withinEditDistance(a, b, max) {
  const la = a.length
  const lb = b.length
  if (Math.abs(la - lb) > max) return false
  let prev = new Array(lb + 1)
  for (let j = 0; j <= lb; j++) prev[j] = j
  for (let i = 1; i <= la; i++) {
    const cur = new Array(lb + 1)
    cur[0] = i
    let best = i
    for (let j = 1; j <= lb; j++) {
      const cost = a.charAt(i - 1) === b.charAt(j - 1) ? 0 : 1
      let v = prev[j] + 1
      if (cur[j - 1] + 1 < v) v = cur[j - 1] + 1
      if (prev[j - 1] + cost < v) v = prev[j - 1] + cost
      cur[j] = v
      if (v < best) best = v
    }
    if (best > max) return false
    prev = cur
  }
  return prev[lb] <= max
}

/** 在 hay 上滑窗找一段与 token 编辑距离 <= max 的片段，返回其位置 */
function fuzzyWindowPositions(token, hay, max) {
  const lt = token.length
  const sizes = [lt - 1, lt, lt + 1]
  for (let start = 0; start < hay.length; start++) {
    for (const size of sizes) {
      if (size < 1) continue
      const end = start + size
      if (end > hay.length) continue
      if (withinEditDistance(token, hay.slice(start, end), max)) {
        return range(start, size)
      }
    }
  }
  return null
}

/** 廉价的错字预筛：token 里至少有 len-1 个字符在标签中出现，才值得跑编辑距离 */
function sharesEnoughChars(token, hay) {
  if (token.length <= 2) return true
  const used = new Set()
  let found = 0
  for (const ch of token) {
    for (let j = 0; j < hay.length; j++) {
      if (used.has(j)) continue
      if (hay.charAt(j) === ch) {
        used.add(j)
        found += 1
        break
      }
    }
  }
  return found >= token.length - 1
}

const SCORE = {
  codeExact: 1000,
  codePrefix: 880,
  labelPrefix: 820,
  labelSub: 700,
  subseq: 430,
  charset: 300,
  typo: 240,
}

/**
 * 单个词对一个符号打分。
 * 返回 { score, marks, fuzzy } 或 null（不匹配）。
 *   marks —— 归一化标签上的命中位置，用于高亮（编码命中时为 null）
 *   fuzzy —— 是否属于「真·模糊」（第 5~7 档）
 */
function scoreToken(token, code, label) {
  if (code === token) {
    return { score: SCORE.codeExact, marks: null, fuzzy: false }
  }
  if (/^[a-z]/.test(token) && code.startsWith(token)) {
    return { score: SCORE.codePrefix, marks: null, fuzzy: false }
  }

  const idx = label.indexOf(token)
  if (idx === 0) {
    return { score: SCORE.labelPrefix, marks: range(0, token.length), fuzzy: false }
  }
  if (idx > 0) {
    return {
      score: SCORE.labelSub - Math.min(40, idx * 2),
      marks: range(idx, token.length),
      fuzzy: false,
    }
  }

  const sub = subsequencePositions(token, label)
  if (sub) {
    const span = sub[sub.length - 1] - sub[0] + 1
    const gap = span - token.length
    return {
      score: SCORE.subseq - Math.min(150, gap * 8),
      marks: sub,
      fuzzy: true,
    }
  }

  if (token.length >= 2) {
    const chars = positionsOfChars(token, label)
    if (chars) {
      const span = Math.max.apply(null, chars) - Math.min.apply(null, chars) + 1
      return {
        score: SCORE.charset - Math.min(100, (span - token.length) * 4),
        marks: chars,
        fuzzy: true,
      }
    }
    if (sharesEnoughChars(token, label)) {
      // 容错只在 token 够长时开：两字词允许 1 个错字 = 50% 错误率，
      // 会把「内识」这种查询匹配到「硬件识别正常」，噪音盖过收益。
      if (token.length >= 3) {
        const near = fuzzyWindowPositions(token, label, 1)
        if (near) return { score: SCORE.typo, marks: near, fuzzy: true }
      }
    }
  }

  return null
}

/** 预编译索引：一次性把标签归一化好，之后每次按键只做匹配 */
export function buildIndex(items) {
  return (items || []).map((item) => {
    const { text, map } = normalize(item.label)
    return Object.assign({}, item, { _label: text, _labelMap: map })
  })
}

/**
 * 在索引上执行模糊搜索。
 * 返回 [{ ...原字段, _marks: [原标签下标], _fuzzy: bool }]，已按相关度排序并截断。
 */
export function search(index, query, limit) {
  const tokens = tokenize(query)
  if (!tokens.length) return []
  const max = limit || 24
  const scored = []

  for (const item of index || []) {
    const code = String(item.code || "").toLowerCase()
    const marks = new Set()
    let total = 0
    let matched = 0
    let fuzzy = false
    let ok = true

    for (const token of tokens) {
      const hit = scoreToken(token, code, item._label)
      if (!hit) {
        ok = false
        break
      }
      total += hit.score
      matched += token.length
      if (hit.fuzzy) fuzzy = true
      if (hit.marks) for (const p of hit.marks) marks.add(p)
    }
    if (!ok) continue

    // 覆盖率：命中的字数占标签全长的比例，偏好更贴题的短标签
    const coverage = Math.min(1, matched / Math.max(1, item._label.length))
    const original = []
    marks.forEach((p) => {
      const o = item._labelMap[p]
      if (o !== undefined) original.push(o)
    })
    original.sort((a, b) => a - b)

    scored.push({ item, score: total + coverage * 40, marks: original, fuzzy })
  }

  scored.sort(
    (a, b) =>
      b.score - a.score ||
      a.item._label.length - b.item._label.length ||
      String(a.item.code).localeCompare(String(b.item.code))
  )

  return scored.slice(0, max).map(({ item, marks, fuzzy }) => {
    const rest = Object.assign({}, item)
    delete rest._label
    delete rest._labelMap
    rest._marks = marks
    rest._fuzzy = fuzzy
    return rest
  })
}

/** 把 marks 切成 [{ text, on }] 片段，供模板循环渲染高亮 */
export function highlightSegments(label, marks) {
  if (!label || !marks || !marks.length) return null
  const set = new Set(marks)
  const segments = []
  let buffer = ""
  let on = false
  for (let i = 0; i < label.length; i++) {
    const current = set.has(i)
    if (current !== on && buffer) {
      segments.push({ text: buffer, on })
      buffer = ""
    }
    on = current
    buffer += label.charAt(i)
  }
  if (buffer) segments.push({ text: buffer, on })
  return segments
}
