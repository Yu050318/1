/**
 * 工作台共享状态（模块级单例）
 *
 * v2.0 的核心变化：现象从 5 个变成 629 个，不可能平铺成复选框。
 * 因此状态模型改成「观测集 + 候选集」：
 *
 *   observed  已标注的现象 { code: true|false }   —— 只有用户明确标注过的才在这里
 *   staged    待标注的候选 code 列表               —— 来自分诊入口 / 类别 / 反向问询
 *
 * 「未观察」不在 observed 里出现 —— 这正是后端三值语义的要求：
 * 没标注 ≠ 观察到了不成立。整个前端不允许产生这个歧义。
 */
import { computed, reactive, ref } from 'vue'

import * as api from '../api/diagnose'
import { buildIndex, search as fuzzySearch } from '../utils/fuzzy'

export const backendOnline = ref(false)
export const meta = ref(null)

/** 全量符号表（E 现象 + F 结论），启动时一次拉取，之后本地过滤 */
export const symbols = ref([])
export const symbolMap = computed(() => {
  const m = {}
  for (const s of symbols.value) m[s.code] = s
  return m
})

/** 已标注现象：code -> true / false */
export const observed = reactive({})

/** 待标注候选（有序、去重） */
export const staged = ref([])

/** 分诊入口数据 */
export const triage = ref(null)
/** 当前展开的类别详情 */
export const category = ref(null)
export const categoryName = ref('')

/**
 * 当前选定的**排查方向**（分诊入口选中一个类别后生效）。
 *
 * 作用只有一个：让「下一步」在用户**还没标注任何现象**时就有第一问可问。
 * 它**不是过滤器**，不会把后续推理限制在这个方向内 —— 第一问答完就交给后端，
 * 真实诊断本来就会跨方向（按下电源键无反应这条证据，同时属于好几个方向）。
 *
 * 形如：{ kind:'category', name, symptomCount, ruleCount, conclusionCount, rules[], codes[] }
 */
export const direction = ref(null)
export function setDirection(d) {
  direction.value = d
}
export function clearDirection() {
  direction.value = null
}

/** 最近一次推理结果（三值正向链式） */
export const result = ref(null)
/**
 * 最近一次概率推理结果（Noisy-OR 贝叶斯网络）。
 *
 * 与 result 同源并发取回 —— 前者给「确凿命中的结论」，后者给
 * 「各可能原因的概率分布」。用户看到「一个问题可能有多个原因，
 * 你应该给我概率而不是一直问我」，这个 ref 就是那个概率。
 * 概率接口失败时为 null，界面降级为不显示概率区（不影响主流程）。
 */
export const probs = ref(null)
export const loading = ref(false)

/** 反向问询结果（弹层） */
export const askResult = ref(null)
export const askLoading = ref(false)

/** 「推理思考流」浮层 */
export const streamOpen = ref(false)
/** 每次产生新结果时 +1 —— 驱动浮层重播（单纯 open 无法区分「换了一批结果」） */
export const streamSeq = ref(0)
export function openStream() {
  streamOpen.value = true
}
export function closeStream() {
  streamOpen.value = false
}

/* ------------------------------------------------------------------ */
/* 派生状态                                                            */
/* ------------------------------------------------------------------ */
export const observableSymbols = computed(() =>
  symbols.value.filter((s) => s.kind === 'E' && !s.is_context)
)

export const observedCodes = computed(() => Object.keys(observed))
export const observedCount = computed(() => Object.keys(observed).length)

export const observedList = computed(() =>
  Object.keys(observed).map((code) => ({
    code,
    label: symbolMap.value[code]?.label || code,
    value: observed[code],
    isNew: symbolMap.value[code]?.source === 'overlay',
  }))
)

export const stagedList = computed(() =>
  staged.value
    .filter((code) => !(code in observed))
    .map((code) => ({
      code,
      label: symbolMap.value[code]?.label || code,
      isNew: symbolMap.value[code]?.source === 'overlay',
    }))
)

export const canSubmit = computed(() => observedCount.value > 0)

/* ------------------------------------------------------------------ */
/* 操作                                                                */
/* ------------------------------------------------------------------ */
/** 标注 / 取消标注。value 为 null 表示回到「未观察」（从 observed 移除） */
export function setState(code, value) {
  if (value === null || value === undefined) {
    delete observed[code]
  } else {
    observed[code] = value
    // 已标注的从候选区移除
    staged.value = staged.value.filter((c) => c !== code)
  }
}

/**
 * 加入待标注区（不改变观测状态）。
 * 返回**实际新增**的条数 —— 已标注过或已在候选里的会被跳过，
 * 调用方据此给反馈；否则用户会碰到「点了没反应」。
 */
export function stage(codes) {
  const list = Array.isArray(codes) ? codes : [codes]
  const next = [...staged.value]
  let added = 0
  for (const c of list) {
    if (!c || c in observed || next.includes(c)) continue
    next.push(c)
    added += 1
  }
  staged.value = next
  return added
}

export function unstage(code) {
  staged.value = staged.value.filter((c) => c !== code)
}

export function clearAll() {
  for (const k of Object.keys(observed)) delete observed[k]
  staged.value = []
  result.value = null
  probs.value = null
}

export function evidences() {
  return { ...observed }
}

/* ------------------------------------------------------------------ */
/* 本地模糊搜索（不打后端 —— 630 条在前端过滤是毫秒级）                  */
/* ------------------------------------------------------------------ */
/**
 * 匹配算法在 utils/fuzzy.js（纯函数、可单测）。
 * 这里只负责「预编译索引 + 缓存」：标签归一化是 O(总字数)，
 * 不能每次按键都重做，所以按 symbols 数组的引用身份缓存。
 */
let _searchIndex = null
let _searchIndexSource = null

function searchIndex() {
  if (_searchIndexSource !== symbols.value) {
    _searchIndexSource = symbols.value
    _searchIndex = buildIndex(observableSymbols.value)
  }
  return _searchIndex
}

/** 模糊搜索现象。返回项含 _marks（高亮位置）与 _fuzzy（是否为真·模糊命中） */
export function localSearch(q, limit = 24) {
  return fuzzySearch(searchIndex(), q, limit)
}

/* ------------------------------------------------------------------ */
/* 启动 / 请求                                                          */
/* ------------------------------------------------------------------ */
export async function bootstrap() {
  try {
    const h = await api.getHealth()
    backendOnline.value = true
    meta.value = h
  } catch (e) {
    backendOnline.value = false
    return
  }
  try {
    const [m, sym, tr] = await Promise.all([
      api.getMeta(),
      api.getSymbols(),
      api.getTriage(),
    ])
    meta.value = { ...meta.value, ...m }
    symbols.value = sym.items || []
    triage.value = tr
  } catch (e) {
    // 元信息拿不到不影响主流程，只是入口区会空
  }
}

export async function loadCategory(name) {
  categoryName.value = name
  category.value = null
  try {
    category.value = await api.getCategory(name)
  } catch (e) {
    category.value = null
    throw e
  }
}

/**
 * 发起推理。
 *
 * @param {object} [opts]
 * @param {boolean} [opts.openStream=false]
 *   是否在推理完成后自动弹开「思考流」浮层。**默认不弹**：
 *   它里面每条缺口/补采建议都带一对「成立/不成立」，自动弹开会和右栏「下一步」
 *   抢注意力，是「要点的东西太多」的主要来源。想看推理过程请点右栏的「思考流」按钮。
 *   无论是否弹开，streamSeq 都会 +1，所以之后手动打开仍能看到最新一段日志。
 */
export async function submit(opts = {}) {
  const { openStream: autoOpen = false } = opts
  if (!canSubmit.value) throw new Error('请至少标注一项现象（成立或不成立）。')
  loading.value = true
  try {
    const ev = evidences()
    // 规则推理与概率推理并发。概率失败就降级（probs=null），
    // 绝不能因为概率算不出来就让整个推理失败 —— 主线是规则推理。
    const [ruleRes, probRes] = await Promise.all([
      api.runInfer(ev),
      api.runBayes(ev).catch(() => null),
    ])
    result.value = ruleRes
    probs.value = probRes
    // 新结果 → 序号 +1（驱动浮层：换了一批结果要重播/追加）
    streamSeq.value += 1
    if (autoOpen) streamOpen.value = true
    return ruleRes
  } finally {
    loading.value = false
  }
}

export async function askGoal(goal) {
  askLoading.value = true
  askResult.value = null
  try {
    askResult.value = await api.runAsk(goal, evidences())
    return askResult.value
  } finally {
    askLoading.value = false
  }
}

export function closeAsk() {
  askResult.value = null
}
