<script setup>
/**
 * ThoughtStream —— 「推理思考流」浮层（右侧滑出 · 逐条打字回放）
 *
 * ## 它是干什么的（v2.1 定位变更）
 * v2.0 里它只是个**事后回放器**：每条缺口/补采建议都挂一对「成立/不成立」，
 * 屏幕上同时冒出二三十个并列决策点，和右栏「下一步」抢注意力 ——
 * 用户反馈「要点的东西太多、很杂乱」。
 *
 * v2.1：**「一步步问我」这件事本身就发生在这里**。
 *   · 日志区 = 纯叙述（我收到了什么 → 我推了什么 → 还差什么），**不含按钮**；
 *   · 底部常驻问答区 = 全屏唯一的行动点，一次只问一个问题，答完自动续问下一问；
 *   · 问到该停的时候（见 utils/convergence.js）直接给「判断已定」。
 * v2.3：**全站唯一推理视图**。右栏一次性展示（ResultPanel）已删除，
 * 「当前判断」概率条挪进底部（footer 最上），状态行在工作台卡头。
 *
 * v2.2：日志**只讲当前这一步**。
 * v2.1 虽然把按钮收走了，但 `buildLines` 仍把整份结果摊开 ——
 * 十几条部分命中（每条再挂 2 个缺口）+ 全部补采建议一次铺满，
 * 看上去还是「一次性全倒出来」，而且和底部问答区在讲同一件事。
 * 现在 ③ 只展开「与当前提问相关」的 1~2 条结论，其余收成一行指路；
 * 补采建议整块删掉（底部问答区就是它的执行体）。
 *
 * 数据源：POST /api/chat/rule 的返回体，后端**零改动**。
 *   reason_path  → 每轮触发了哪条规则、推出什么结论、是否用了 F 前提
 *   near_misses  → 只差 1~2 项证据的接近结论（**按需**展示，不再全铺）
 *   questions    → 补采建议（现由底部问答区承担，日志不再重复列）
 *   conflicts    → 边界冲突提示
 *
 * 设计：把一个"黑盒推理"摊开成可读的执行日志 —— 让它看起来像在思考。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import {
  closeStream,
  direction,
  evidences,
  loading,
  observedCount,
  observedList,
  result,
  staged,
  streamOpen,
  streamSeq,
  submit,
} from '../stores/workspace'
import { useNextQuestion } from '../composables/useNextQuestion'
import { CONFIDENT_PERCENT } from '../utils/convergence'

/* 打字节奏：单字耗时按行长自适应，行与行之间留呼吸 */
const CHAR_MIN = 4
const CHAR_MAX = 13
const LINE_GAP = 100
const PHASE_GAP = 240

const bodyEl = ref(null)
const typed = ref([])
const typing = ref(null)
const finished = ref(false)
/** 用户是否还贴着底部 —— 手动往上翻历史时不强拉回 */
const stick = ref(true)
/** 当前是第几段（每推理一次 +1，日志按段累积） */
const sessionNo = ref(0)

let runId = 0
let timer = null
/** 已经播到第几次推理（用于区分「新结果」与「单纯打开浮层」） */
let lastSeq = -1

/* ------------------------------------------------------------------ */
/* 「一步步问」 —— 模块级单例（useNextQuestion）                        */
/* ------------------------------------------------------------------ */
/*
 * 候选问题、跳过计数、收敛覆盖全部来自 useNextQuestion 单例。
 * 右栏一次性展示已移除（v2.3），这里是**全站唯一**的问答界面；
 * 单例结构保留 —— 未来若再加显示位，天然共享同一份问题。
 */
const {
  ranked,
  next,
  judgement,
  stopped,
  verdict,
  lastQA,
  answeredCount,
  answerNext,
  wantMore,
  stopAsking,
  lastImprove,
} = useNextQuestion()

/**
 * 收敛时把握够不够高。
 * 低于 CONFIDENT_PERCENT 不说「判断已定」—— 用户搜了 5 个现象直接点推理、
 * 一问没答也会触发收敛（answeredCount≥5），此时概率可能只有 30%，
 * 写「判断已定」是误导。改说「先到这里，可继续追问」。
 */
const confident = computed(
  () => !verdict.value || verdict.value.percent >= CONFIDENT_PERCENT
)

/* ------------------------------------------------------------------ */
/** 「当前判断」里展开推导的那一条（fault_code）；空 = 全部折叠 */
const openJudge = ref('')
function toggleJudge(code) {
  openJudge.value = openJudge.value === code ? '' : code
}

/* 改了标注但还没重新推理的项数 —— 驱动底部「重新推理」按钮              */
/* ------------------------------------------------------------------ */
/** 上次推理时用的事实快照（JSON），用于算 diff */
const evSnapshot = ref('')

const pendingCount = computed(() => {
  if (!result.value) return 0
  let prev = {}
  try {
    prev = JSON.parse(evSnapshot.value || '{}')
  } catch (e) {
    prev = {}
  }
  const cur = evidences()
  const keys = new Set([...Object.keys(prev), ...Object.keys(cur)])
  let n = 0
  for (const k of keys) if (prev[k] !== cur[k]) n += 1
  return n
})

async function rerun() {
  if (loading.value) return
  try {
    await submit()
  } catch (e) {
    ElMessage.warning(e?.message || '推理失败，请检查后端服务。')
  }
}

/* ------------------------------------------------------------------ */
/* 把结果体摊平成「一行一动作」的日志                                    */
/**
 * 阶段轨道 —— 常驻在面板顶部，回答「现在走到哪一步了」。
 *
 * 之前只有底栏一行「第 N 段」，那是个没有上下文的裸数字：
 * 用户看不出「第 2 段」指第 2 次推理、还是第 2 个问题。
 * 换成四个有名字的阶段，谁亮着就是当前位置：
 *   选方向 → 采证 → 推理 → 定性
 *
 * state: done（已完成）/ active（当前）/ todo（未到）
 */
const phaseTrack = computed(() => {
  const hasDir = !!direction.value
  const obsN = observedList.value.length
  const hasResult = !!result.value
  const v = verdict.value
  const hasVerdict = !!v

  return [
    {
      key: 'dir',
      label: '选方向',
      value: hasDir ? direction.value.name : '',
      state: hasDir ? 'done' : 'active',
    },
    {
      key: 'obs',
      label: '采证',
      value: obsN ? `${obsN} 项` : '',
      state: obsN ? 'done' : hasDir ? 'active' : 'todo',
    },
    {
      key: 'infer',
      label: '推理',
      value: hasResult
        ? `${result.value.stats?.evaluated ?? 0}/${result.value.stats?.rules ?? 0} 条`
        : '',
      state: hasResult ? 'done' : obsN ? 'active' : 'todo',
    },
    {
      key: 'verdict',
      label: '定性',
      value: hasVerdict ? `${v.percent}%` : '',
      state: hasVerdict ? (v.percent >= CONFIDENT_PERCENT ? 'done' : 'active') : 'todo',
    },
  ]
})

/* ------------------------------------------------------------------ */
function buildLines(res, obs, q, qa, improve) {
  const out = []

  /* 每行结构：{ cls, tag?, text, expr?, note? }
     tag  = 行首固定宽度的编号列（无则占位，保持正文左边缘对齐）
     text = 主句（逐字打字）
     expr = 语义逻辑式（Rk: IF E… ∧ ¬E… ⇒ F…），弱化的第二行
     note = 补充说明，另起一行、按语义分色（成立 / 不成立）

     整段按**问答记录**组织，而不是复述推理内部状态：
     问题 → 用户回答 → 规则检索（有/无命中）→ 当前判断 → 继续提问 */

  if (!res) {
    // 方向第一问：还没有事实、没跑过推理 —— 先把「在哪个方向、在问什么」摆出来
    out.push({
      cls: 'phase',
      text: direction.value
        ? `已进入方向「${direction.value.name}」`
        : '等待开始 —— 先选方向或标注现象',
    })
    /* 「问题：XXX」**不重复**了 —— 底部提问卡已经把同一个问题大字摆着。
       日志区再写一遍，用户会看到同一句话出现两次（截图中就是这个现象）。 */
    if (q) {
      out.push({ cls: 'miss', text: '底部已给出本轮要确认的现象，等你回答。' })
    }
    return out
  }

  const path = res.reason_path || []
  const conflicts = res.conflicts || []

  /* ① 本轮的问答（由 useNextQuestion 记录，后端返回值里没有这一项） */
  if (qa) {
    out.push({ cls: 'qa', tag: qa.symbol, text: `问题：${qa.label || '（未命名现象）'}` })
    out.push({
      cls: qa.value ? 'ans-y' : 'ans-n',
      text: `用户回答：${qa.value ? '成立' : '不成立'}`,
    })
  } else {
    /* 手动点「开始推理」——没有问答，就把本次依据的事实列出来 */
    out.push({ cls: 'phase', text: `本次推理依据 ${obs.length} 项事实` })
    for (const o of obs) {
      out.push({
        cls: o.value ? 'in-true' : 'in-false',
        tag: o.code,
        text: o.label,
        note: { meta: o.value ? '成立' : '不成立' },
      })
    }
  }

  /* ② 规则检索：拿事实库去匹配规则，看有没有被**完全满足**的 */
  if (path.length) {
    out.push({ cls: 'phase', text: `规则检索 · 命中 ${path.length} 条规则` })
    const show = path.slice(0, 8)
    for (const p of show) {
      const chained = p.uses_f_premise && p.uses_f_premise.length
      out.push({
        cls: chained ? 'fire chain' : 'fire',
        tag: p.rule_id,
        text: p.conclusion_text,
        expr: p.logic_expression || '',
        note: chained ? { meta: '链式推出' } : null,
      })
    }
    if (path.length > show.length) {
      out.push({ cls: 'miss', text: `……另有 ${path.length - show.length} 条命中规则` })
    }
  } else {
    out.push({ cls: 'miss', text: '规则检索 · 没有规则被完全满足' })
  }

  /* 冲突提示（事实之间互相矛盾时后端会给出） */
  for (const c of conflicts) out.push({ cls: 'warn', text: c.message })

  /* 引擎侧的开销（版本 2 剪枝）：这一轮真正核对了多少条规则。
     放在「规则检索」块的正下方 —— 命中几条是结果，评估几条是代价，
     两句挨着看才知道「只算了 16 条就得到这些结论」。
     老后端没有 stats 字段时不显示这一行。 */
  const st = res.stats
  if (st && st.rules) {
    out.push({
      cls: 'miss',
      text:
        `规则检索 · 索引剪枝后实际评估 ${st.evaluated} / ${st.rules} 条规则` +
        `（省下 ${Math.round((st.prune_rate || 0) * 100)}%）`,
    })
  }

  /* ③ 当前判断 —— 有证据支撑的概率排名（口径与头部、底部概率条一致）。
     带「较上轮 ±X%」：不改动的轮次能一眼看出停滞，
     平台的自动停止（连续 3 轮 <5%）就不是突然发生。 */
  const v = verdict.value
  if (v) {
    const delta =
      improve === null || improve === undefined
        ? ''
        : `（较上轮 ${improve > 0 ? '+' : ''}${improve}%）`
    out.push({ cls: 'done', text: `当前判断 · 把握 ${v.percent}%${delta} · ${v.fault}` })
  }

  /* ④ 下一问 —— **不重复**底部提问卡的内容。
     日志区说「继续提问：XXX」、底部再说一遍「下一步 XXX」，同一句话出现两次；
     底部本来就是全屏唯一的提问处，日志区不需要重复。 */
  if (!q) {
    out.push({ cls: 'miss', text: '没有可继续提问的现象了' })
  }
  return out
}

const lines = computed(() =>
  buildLines(result.value, observedList.value, next.value, lastQA.value, lastImprove.value)
)

/** 本次推理产出的结论条数（头部口径）：触发规则为空时用来判断该说「结论 0」还是「证据不足」 */
const hitCount = computed(() =>
  Object.values(result.value?.conclusions || {}).reduce(
    (n, arr) => n + (arr ? arr.length : 0),
    0
  )
)
/**
 * 底栏进度文案。
 *
 * 原来是「第 1 段」—— 一个没有上下文的裸数字，用户看不懂「第几段」指什么。
 * 改成「已答 N 问」：问答是这个浮层唯一在推进的东西，问答数才有意义。
 * 推理轮次已经由顶部的阶段轨道承担了（「推理」那一格显示评估了多少条规则）。
 */
const progress = computed(() => {
  if (sessionNo.value === 0) return '就绪'
  const asked = answeredCount.value
  return asked ? `已答 ${asked} 问 · 第 ${sessionNo.value} 轮推理` : `第 ${sessionNo.value} 轮推理`
})
const stagedCount = computed(() => staged.value.length)
/** 本段是否已经打完了（决定「跳过」按钮是否显示） */
const currentDone = computed(() => finished.value)

/* ------------------------------------------------------------------ */
/* 打字机（**增量追加**：新一段接在旧日志后面，不清屏）                  */
/* ------------------------------------------------------------------ */
function sleep(ms) {
  return new Promise((resolve) => {
    timer = setTimeout(resolve, ms)
  })
}

/* 程序化滚动会触发 scroll 事件，用标志避免把自己的滚动误判成「用户手动上翻」 */let autoScrolling = false
let autoScrollTimer = null

async function scrollToEnd(force = false) {
  if (!force && !stick.value) return
  await nextTick()
  const el = bodyEl.value
  if (!el) return
  autoScrolling = true
  el.scrollTop = el.scrollHeight
  clearTimeout(autoScrollTimer)
  autoScrollTimer = setTimeout(() => {
    autoScrolling = false
  }, 420)
}

function onScroll() {
  if (autoScrolling) return
  const el = bodyEl.value
  if (!el) return
  stick.value = el.scrollHeight - el.scrollTop - el.clientHeight < 80
}

/**
 * 把当前结果追加成一段新日志。
 * fresh=true 时先清屏（首次打开 / 点「重播」）。
 */
async function play({ fresh = false } = {}) {
  const me = ++runId
  clearTimeout(timer)
  typing.value = null
  finished.value = false

  if (fresh) {
    typed.value = []
    sessionNo.value = 0
  }

  /* 分隔标题**同步**插入，这样「跳过」时它必然已在，不用再补 */
  sessionNo.value += 1
  typed.value = [
    ...typed.value,
    {
      cls: 'sep',
      text: `第 ${sessionNo.value} 次回复 · ${observedCount.value} 项事实`,
    },
  ]
  stick.value = true
  await scrollToEnd(true)
  await sleep(fresh ? 80 : 300)
  if (me !== runId) return

  for (const line of lines.value) {
    if (me !== runId) return
    const text = line.text || ''
    if (!text) {
      typed.value = [...typed.value, line]
      continue
    }
    const delay = Math.min(CHAR_MAX, Math.max(CHAR_MIN, Math.round(520 / text.length)))
    for (let i = 1; i <= text.length; i += 1) {
      if (me !== runId) return
      typing.value = { ...line, shown: text.slice(0, i) }
      await sleep(delay)
    }
    if (me !== runId) return
    typing.value = null
    typed.value = [...typed.value, line]
    await scrollToEnd()
    await sleep(line.cls === 'phase' ? PHASE_GAP : LINE_GAP)
  }
  if (me !== runId) return
  finished.value = true
  scrollToEnd()
}

/** 跳过动画：把本段剩余内容一次铺完（历史段不动） */
function skip() {
  runId += 1
  clearTimeout(timer)
  typing.value = null
  typed.value = [...typed.value, ...lines.value]
  finished.value = true
  scrollToEnd(true)
}

/** 重播：清屏，把最新一次推理从头打一遍 */
function replay() {
  play({ fresh: true })
}

/* 打开浮层 / 产生新结果 → 决定是「追加」还是「从头播」 */
watch([streamOpen, streamSeq], () => {
  if (!streamOpen.value) {
    runId += 1
    clearTimeout(timer)
    // 关浮层 = 停止回放。必须把 finished 归位：
    // 否则打字中途关掉再打开，finished 会一直停在 false，
    // 「成立 / 不成立」被 `!finished` 永久禁用，用户再也答不了。
    // （代价是本段可能只打了半截；点「重播」即可看全。）
    typing.value = null
    finished.value = true
    return
  }
  const empty = typed.value.length === 0
  if (empty || lastSeq !== streamSeq.value) {
    lastSeq = streamSeq.value
    play({ fresh: empty })
  }
})

/* 每次拿到新结果 → 记下本次推理所用的事实（用于算「改了但没重推」的项数）；
   清空标注 → result 归 null → 日志一并清空 */
watch(result, (v) => {
  if (v) {
    evSnapshot.value = JSON.stringify(evidences())
    return
  }
  runId += 1
  clearTimeout(timer)
  typed.value = []
  typing.value = null
  finished.value = false
  sessionNo.value = 0
  lastSeq = -1
  evSnapshot.value = ''
})

function onKey(e) {
  if (e.key === 'Escape' && streamOpen.value) closeStream()
}

window.addEventListener('keydown', onKey)
onBeforeUnmount(() => {
  runId += 1
  clearTimeout(timer)
  clearTimeout(autoScrollTimer)
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <Transition name="fade">
    <div v-if="streamOpen" class="st-mask" @click="closeStream" />
  </Transition>

  <aside class="stream" :class="{ open: streamOpen }">
    <header class="st-head">
      <!-- 终端窗口三色点：纯装饰，暗示「这是一台跑推理的机器」 -->
      <span class="st-dots" aria-hidden="true">
        <i /><i /><i />
      </span>
      <span class="st-pulse" />
      <span class="st-title">推理思考流</span>
      <div class="st-tools">
        <button type="button" class="st-btn" title="清屏后重打最新一次推理" @click="replay">
          重播
        </button>
        <button
          v-if="!currentDone && lines.length"
          type="button"
          class="st-btn"
          title="跳过动画，直接铺完本段"
          @click="skip"
        >
          跳过
        </button>
        <button type="button" class="st-btn close" title="关闭思考流" @click="closeStream">
          关闭
        </button>
      </div>
    </header>

    <!-- 状态条：口径统一 —— 有概率判断时优先展示「把握」，规则统计退居后备。
         否则会出现「判断已定 46.4%」和「结论 0」同屏打架。
         这是**独立一行**而不是塞在标题旁边：塞进去时标题会被状态挤到只剩一个色块。 -->
    <div class="st-status">
      <span class="st-status-lead">
        <template v-if="verdict">{{ verdict.fault }}</template>
        <template v-else-if="result && (result.fired_count || hitCount)">
          规则命中 {{ result.fired_count }} 条
        </template>
        <template v-else-if="result">尚无结论 · 证据不足</template>
        <template v-else>未推理</template>
      </span>
      <span v-if="verdict" class="st-status-pct">{{ verdict.percent }}%</span>
      <span v-else-if="result" class="st-status-sub">
        结论 {{ hitCount }} · 剪枝 {{ Math.round((result.stats?.prune_rate || 0) * 100) }}%
      </span>
    </div>

    <!-- 阶段轨道：把「现在走到哪一步」常驻在面板里。
         之前只有一行「第 N 段」浮在底栏，没有上下文，
         用户不知道「第 2 段」是指第 2 次推理还是第 2 个问题。
         这里改成四个有名字的阶段，谁亮着就是当前位置。 -->
    <ol class="st-phases">
      <li
        v-for="p in phaseTrack"
        :key="p.key"
        class="ph-item"
        :class="p.state"
      >
        <span class="ph-dot" />
        <span class="ph-label">{{ p.label }}</span>
        <span v-if="p.value" class="ph-value">{{ p.value }}</span>
      </li>
    </ol>

    <div ref="bodyEl" class="st-body" @scroll.passive="onScroll">
      <div
        v-for="(l, i) in typed"
        :key="'d' + i"
        class="line"
        :class="[l.cls, { noted: !!l.note }]"
      >
        <span class="l-tag" :class="{ empty: !l.tag }">{{ l.tag || '' }}</span>
        <span class="l-text">{{ l.text }}</span>
        <span v-if="l.expr" class="l-expr">{{ l.expr }}</span>
        <span v-if="l.note" class="l-note">
          <span v-if="l.note.head" class="n-k">
            {{ l.note.head }} {{ (l.note.marks || []).length }} 项
          </span>
          <span v-if="l.note.head && l.note.meta" class="n-sep">｜</span>
          <span v-if="l.note.meta" class="n-meta">{{ l.note.meta }}</span>

          <span v-if="l.note.marks && l.note.marks.length" class="gap-list">
            <span
              v-for="m in l.note.marks"
              :key="m.symbol"
              class="gap-row"
              :class="{ self: m.self }"
            >
              <span class="gi-code">{{ m.symbol }}</span>
              <span v-if="m.label" class="gi-label">{{ m.label }}</span>
              <span
                v-if="m.want !== null && m.want !== undefined"
                class="gi-need"
                :class="m.want ? 'y' : 'n'"
                :title="`这条结论要这项实测为「${m.want ? '成立' : '不成立' }」才会被满足`"
              >需{{ m.want ? '成立' : '不成立' }}</span>
            </span>
          </span>
        </span>
      </div>

      <div v-if="typing" class="line typing" :class="typing.cls">
        <span class="l-tag" :class="{ empty: !typing.tag }">{{ typing.tag || '' }}</span>
        <span class="l-text">{{ typing.shown }}<i class="caret" /></span>
      </div>

      <div v-if="!finished && !typing && typed.length" class="line waiting">
        <span class="l-text">继续推理中…</span>
      </div>
    </div>

    <footer class="st-foot">
      <!-- 当前判断：概率条。右栏一次性展示已移除，这里是全站唯一的概率视图。
           每行可点开看「这个百分比怎么算出来的」——默认折叠，不点不占地方 -->
      <div v-if="judgement.length" class="qa-judge">
        <div class="qj-head">
          <span class="qj-kicker">当前判断</span>
          <span class="qj-note">按证据置信度 · 点一行看百分比怎么来的</span>
        </div>
        <div v-for="j in judgement.slice(0, 3)" :key="j.fault_code" class="qj-item">
          <button type="button" class="qj-row" @click="toggleJudge(j.fault_code)">
            <span class="qj-name" :title="j.fault">{{ j.fault }}</span>
            <span class="qj-bar"><i :style="{ width: j.bar + '%' }" /></span>
            <span class="qj-pct">{{ j.percent }}%</span>
            <span class="qj-caret">{{ openJudge === j.fault_code ? '收起' : '推导' }}</span>
          </button>

          <div v-if="openJudge === j.fault_code" class="qj-why">
            <div v-for="r in j.rules || []" :key="r.rule_id" class="qjr">
              <div class="qjr-line">
                <span class="qjr-id">{{ r.rule_id }}</span>
                <span class="qjr-expr">{{ r.logic }}</span>
              </div>
              <div class="qjr-meta">
                前提 {{ r.satisfied }}/{{ r.required }}<template v-if="(r.missing || []).length"
                  >（缺 {{ r.missing.join('、') }}）</template
                >
                · 激活值 <b>{{ r.activation }}</b>
              </div>
            </div>

            <div class="qjr-sum">
              <template v-if="(j.rules || []).length > 1">
                多条规则 OR 合并：1 − Π(1 − 激活值)
              </template>
              <template v-else>单条规则：把握 = 激活值</template>
              = <b>{{ j.percent }}%</b>
            </div>

            <div class="qjr-note">
              概率不要求前提<b>全部</b>满足 —— 部分满足的规则按激活值折减后再合并，
              所以会出现「规则检索 · 没有规则被完全满足」、但某个候选仍有百分比的情况。
            </div>
          </div>
        </div>
      </div>

      <!-- ⓪ 一步步问 —— 浮层里唯一的回答入口（日志区已无任何按钮） -->
      <!-- 收敛态必须在 next 存在时才显示：没有候选问题时 stopped 也恒为 true，
           若只看 stopped，页面一进来就会写着「判断已定」。 -->
      <div v-if="next && stopped" class="st-qa settled">
        <div class="qa-head">
          <span class="qa-kicker" :class="{ done: confident }">
            {{ confident ? '判断已定' : '先到这里' }}
          </span>
          <span class="qa-sub">
            {{ confident ? '已有完整规则成立，可按判断排查' : '把握还不够高，可继续追问' }}
          </span>
          <button type="button" class="qa-link" @click="wantMore">继续追问</button>
        </div>
        <div v-if="verdict" class="qa-verdict">
          <span class="qa-lead">最可能</span>
          <span class="qa-fault">{{ verdict.fault }}</span>
          <span class="qa-pct">{{ verdict.percent }}%</span>
        </div>
        <div v-else class="qa-verdict">
          <span class="qa-lead">尚未定性</span>
          <span class="qa-fault">证据不足以匹配完整规则</span>
        </div>
      </div>

      <!-- 提问卡：把「编码 / 现象名 / 两个按钮」做成**一张卡**。
           之前它们是三个平级的 flex 子项，现象名（.qa-name）被 .qa-code 的
           背景色盖住一半，截图里那行字几乎全黑 —— 卡片化之后各占各的行，
           现象名是全宽的，永远读得清。 -->
      <div v-else-if="next" class="st-qa" :class="{ busy: loading }">
        <div class="qa-head">
          <span class="qa-kicker">下一步</span>
          <!-- 手动出口：系统只在把握 ≥70% 时自动停，低概率方向可能问很多轮，
               想提前收手的人从这里「先看结论」（收敛态还有反向的「继续追问」） -->
          <button type="button" class="qa-link end" @click="stopAsking">先看结论</button>
        </div>

        <div class="qa-card">
          <div class="qa-card-top">
            <span class="qa-code">{{ next.symbol }}</span>
            <span class="qa-ask">请确认这一项实测结果</span>
          </div>
          <div class="qa-name">{{ next.label || '（未命名现象）' }}</div>

          <div class="qa-acts">
            <button
              type="button"
              class="qa-btn y"
              :disabled="loading || !finished"
              :title="!finished ? '思考流还在输出，读完再答（或点右上角「跳过」）' : ''"
              @click="answerNext(true)"
            >
              成立
            </button>
            <button
              type="button"
              class="qa-btn n"
              :disabled="loading || !finished"
              :title="!finished ? '思考流还在输出，读完再答（或点右上角「跳过」）' : ''"
              @click="answerNext(false)"
            >
              不成立
            </button>
            <span class="qa-tip">
              <template v-if="loading">推理中…</template>
              <template v-else-if="!finished">正在输出，读完再答…</template>
              <template v-else>
                自动下一问<template v-if="ranked.length > 1"> · 还有 {{ ranked.length - 1 }} 问</template>
              </template>
            </span>
          </div>
        </div>
      </div>

      <!-- 还没有可问的问题：分「还没开始」与「已经问完」两种口径 -->
      <div v-else class="st-qa settled">
        <div class="qa-head">
          <span class="qa-kicker" :class="{ done: !!result }">
            {{ result ? '问完了' : '等待开始' }}
          </span>
          <span class="qa-sub">
            {{ result ? '没有待确认的现象' : '选方向，或在左栏标注现象' }}
          </span>
        </div>
        <div class="qa-verdict">
          <span class="qa-lead">提示</span>
          <span class="qa-fault">
            {{ result ? '补充现象，或换个方向' : '选方向或在左栏标注现象' }}
          </span>
        </div>
      </div>

      <!-- ① 进度 + 在别处改过标注时的同步入口 -->
      <div class="st-bar">
        <span class="ft-progress">{{ progress }}</span>
        <button
          v-if="pendingCount"
          type="button"
          class="ft-run"
          :disabled="loading"
          :title="`有 ${pendingCount} 项标注还没参与推理`"
          @click="rerun"
        >
          {{ loading ? '推理中…' : `重新推理 · ${pendingCount} 项改动` }}
        </button>
        <button v-if="stagedCount" type="button" class="ft-go" @click="closeStream">
          待标注 {{ stagedCount }} 项
        </button>
      </div>
    </footer>
  </aside>
</template>

<style scoped>
/* z-index 压在 Element Plus 弹层之下（EP 自 2000 起递增），
   否则推理后弹出的 ElMessage 会被遮罩盖住 */
.st-mask {
  position: fixed;
  inset: 0;
  background: rgba(4, 7, 14, 0.6);
  backdrop-filter: blur(3px);
  -webkit-backdrop-filter: blur(3px);
  z-index: 1880;
}

.stream {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(560px, 92vw);
  display: flex;
  flex-direction: column;
  /* 终端底：比页面底色更深，形成「独立的一台机器」的感觉 */
  background: linear-gradient(180deg, rgba(11, 16, 30, 0.97), rgba(7, 10, 18, 0.98));
  border-left: 1px solid var(--border-strong);
  box-shadow: -20px 0 70px rgba(0, 0, 0, 0.6), -1px 0 0 0 var(--primary-glow) inset;
  transform: translateX(101%);
  transition: transform 0.38s cubic-bezier(0.22, 0.61, 0.36, 1);
  z-index: 1900;
  will-change: transform;
}

/* 左侧一道青色竖光带 */
.stream::before {
  content: '';
  position: absolute;
  left: -1px;
  top: 0;
  bottom: 0;
  width: 2px;
  background: linear-gradient(
    180deg,
    transparent,
    var(--accent) 18%,
    var(--primary) 52%,
    var(--violet) 82%,
    transparent
  );
  opacity: 0.75;
  pointer-events: none;
}

.stream.open {
  transform: none;
}

/* ---------- 头部 ---------- */
.st-head {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 15px 20px;
  border-bottom: 1px solid var(--border);
  overflow: hidden;
  background: rgba(20, 27, 46, 0.6);
}

/* 标题栏底部的扫描光带 */
.st-head::after {
  content: '';
  position: absolute;
  left: 0;
  bottom: 0;
  height: 2px;
  width: 100%;
  background: linear-gradient(90deg, transparent, var(--accent), transparent);
  opacity: 0.7;
  animation: sweep 3.2s linear infinite;
}

@keyframes sweep {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(100%);
  }
}

/* 终端窗口三色点 */
.st-dots {
  display: inline-flex;
  gap: 5px;
  flex: 0 0 auto;
  margin-right: 2px;
}

.st-dots i {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--danger);
  opacity: 0.75;
}
.st-dots i:nth-child(2) {
  background: var(--warning);
}
.st-dots i:nth-child(3) {
  background: var(--success);
}

.st-pulse {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 10px var(--accent);
  animation: pulse 1.8s ease-out infinite;
  flex: 0 0 auto;
}

@keyframes pulse {
  70% {
    box-shadow: 0 0 0 8px rgba(34, 211, 238, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(34, 211, 238, 0);
  }
}

.st-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--text);
  letter-spacing: 0.4px;
  flex: 0 0 auto;
}

/* ---------- 状态条 ----------
   原来是标题右边的一个 span，flex:1 会把标题挤成一小块，
   而且「未推理 / 把握 46%」用的是等宽字体 + 发光，
   视觉权重比标题还重 —— 截图里看起来就像「未推理」才是标题。
   改成标题**下方独立一行**：左边结论名，右边百分比。 */
.st-status {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 20px;
  border-bottom: 1px solid var(--border);
  background: rgba(10, 15, 28, 0.5);
  flex: 0 0 auto;
}

.st-status-lead {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.st-status-pct {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 15px;
  font-weight: 700;
  color: var(--accent);
  text-shadow: 0 0 18px var(--accent-soft);
}

.st-status-sub {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--text-3);
}

/* ---------- 阶段轨道 ----------
   四个有名字的阶段，回答「现在走到哪一步了」。
   之前只有底栏一行「第 N 段」的裸数字，看不出上下文。 */
.st-phases {
  display: flex;
  align-items: stretch;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
  border-bottom: 1px solid var(--border);
  background: rgba(8, 12, 22, 0.42);
  flex: 0 0 auto;
}

.ph-item {
  position: relative;
  flex: 1 1 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 9px 4px 10px;
  /* 阶段之间用一条细线连起来 */
  border-right: 1px solid var(--border);
}

.ph-item:last-child {
  border-right: none;
}

.ph-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--surface-3);
  border: 1px solid var(--border-strong);
  flex: 0 0 auto;
}

.ph-label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-3);
  letter-spacing: 0.3px;
}

.ph-value {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--text-3);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0.8;
}

/* 当前阶段：青点 + 发光 */
.ph-item.active .ph-dot {
  background: var(--accent);
  border-color: var(--accent);
  box-shadow: 0 0 10px var(--accent);
  animation: pulse 1.8s ease-out infinite;
}

.ph-item.active .ph-label {
  color: var(--accent);
}

.ph-item.active .ph-value {
  color: var(--text-2);
}

/* 已完成：绿点 */
.ph-item.done .ph-dot {
  background: var(--success);
  border-color: var(--success);
  box-shadow: 0 0 7px var(--success-soft);
}

.ph-item.done .ph-label {
  color: var(--text-2);
}

.st-tools {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
}

.st-btn {
  appearance: none;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--text-2);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 5px 10px;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background 0.15s ease;
}

.st-btn:hover {
  color: var(--accent);
  border-color: var(--accent);
  background: var(--accent-soft);
}

/* ---------- 日志区 ---------- */
.st-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px 20px 22px;
  font-family: var(--font-mono);
  font-size: 13.5px;
  line-height: 1.8;
  scroll-behavior: smooth;
  /* 终端底纹：极淡的横向扫描线 */
  background-image: repeating-linear-gradient(
    180deg,
    transparent 0,
    transparent 27px,
    rgba(122, 152, 214, 0.028) 27px,
    rgba(122, 152, 214, 0.028) 28px
  );
}

/* 每行是一个网格：第一列固定宽度放编号，第二列放正文与说明。
   固定列宽是关键 —— 否则 R10 与 R108-O1 宽度不同，正文左边缘会参差。 */
.line {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  column-gap: 10px;
  align-items: baseline;
  padding: 2px 0;
  animation: rise 0.22s ease both;
}

.line.typing {
  animation: none;
}

.line.noted {
  padding-bottom: 7px;
}

@keyframes rise {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* 编号标签：发光小徽章 */
.l-tag {
  grid-column: 1;
  justify-self: stretch;
  text-align: center;
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.2px;
  padding: 1px 4px;
  border-radius: 5px;
  background: var(--surface-3);
  color: var(--text-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  border: 1px solid var(--border);
}

/* 没有编号的行同样占位，让正文左边缘整列对齐 */
.l-tag.empty {
  background: transparent;
  padding: 0;
  border-color: transparent;
}

.l-text {
  grid-column: 2;
  min-width: 0;
  word-break: break-word;
  color: var(--text-2);
}

/* 语义逻辑式（Rk: IF E… ∧ ¬E… ⇒ F…）—— 规则的原始形态。
   弱化成灰色的第二行：它是「这个结论是怎么推出来的」的注脚，
   不能抢过正文，但必须能看全（这是命题逻辑的语义展示，不是装饰） */
.l-expr {
  grid-column: 2;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3);
  word-break: break-all;
  padding-top: 1px;
  opacity: 0.85;
}

/* 补充说明固定落在第二行、与主句同一左边缘。
   内部按语义拆色，避免与主句糊成一片 */
.l-note {
  grid-column: 2;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--text-3);
}

.n-k {
  color: var(--text-3);
}

/* ---------- 缺口现象：**只读**（编码 + 中文名 + 要哪种实测结果） ----------
   这里没有按钮 —— 回答「成立 / 不成立」统一走底部问答区。
   一次推理常有 12 条部分命中、每条 1~2 个缺口，平铺按钮就是
   二三十个并列决策点，正是「要点的东西太多」的来源。 */
.gap-list {
  flex: 0 1 auto;
  display: inline-flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.gap-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 3px 7px;
  min-width: 0;
}

/* 缺口里「现在正问你的就是这一项」—— 加一条左侧竖条让它从并列中跳出来，
   否则用户会以为这些都是待办（这正是被嫌「要点的东西太多」的老毛病） */
.gap-row.self {
  padding-left: 7px;
  border-left: 2px solid var(--accent);
}

.gap-row.self .gi-label {
  color: var(--text);
  font-weight: 600;
}

/* 只给编号不给名字是没用的 —— 用户看不懂 E18 是什么 */
.gi-code {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.2px;
  color: var(--accent);
  text-shadow: 0 0 12px var(--accent-soft);
}

/* 现象名允许折行，不用省略号截断 ——
   E113「断电检查发现内存未完全插入或卡扣未锁定」有 19 个汉字，
   截断会把最关键的后半句吃掉，而名字恰恰是用户最需要看的东西 */
.gi-label {
  flex: 0 1 auto;
  min-width: 0;
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.45;
  color: var(--text-2);
}

/* 「需实测为成立 / 需实测为不成立」—— 说明这条结论需要哪种实测结果。
   写全句子 —— 光一个符号用户不知道在说什么 */
.gi-need {
  flex: 0 0 auto;
  font-size: 11.5px;
  font-weight: 600;
  opacity: 0.92;
}

.gi-need.y {
  color: var(--success);
}

.gi-need.n {
  color: var(--danger);
}

.n-sep {
  color: var(--border-strong);
}

.n-meta {
  color: var(--text-3);
}

/* 问答记录：问题行取正文色（此刻最该读的一行），回答行按成立/不成立分色 */
.line.qa .l-text {
  color: var(--text);
  font-weight: 500;
}

.line.ans-y .l-text {
  color: var(--success);
  font-weight: 500;
}

.line.ans-n .l-text {
  color: var(--danger);
  font-weight: 500;
}

/* 触发规则行的小动作符 */
.line.fire .l-text::before {
  content: '▸ ';
  color: var(--accent);
}

/* 分节标题 */
.line.phase {
  margin-top: 10px;
}

.line.phase .l-text {
  color: var(--accent);
  font-weight: 700;
  letter-spacing: 0.4px;
  text-shadow: 0 0 16px var(--accent-soft);
}

.line.scan .l-text {
  color: var(--text-3);
}

/* 事实输入 —— 类型色集中在「成立 / 不成立」上，
   编号列一律中性灰，整列才是一条直线 */
.line.in-true .l-text,
.line.in-false .l-text {
  color: var(--text);
}

.line.in-true .n-meta {
  color: var(--success);
  font-weight: 600;
}

.line.in-false .n-meta {
  color: var(--danger);
  font-weight: 600;
}

/* 触发规则 */
.line.fire .l-text {
  color: var(--text);
}

.line.chain .n-meta {
  color: var(--accent);
}

/* 无触发 / 截断 */
.line.miss .l-text {
  color: var(--text-3);
}

/* 部分命中 */
.line.near .l-text {
  color: var(--warning);
}

/* 部分命中：主句橙、待补编号蓝、统计灰 —— 三层不撞色 */

/* 补采 */
.line.ask .l-text {
  color: var(--text);
}

.line.ask .n-meta {
  color: var(--accent);
}

/* 冲突 */
.line.warn .l-text {
  color: var(--danger);
}

/* 收敛 */
.line.done {
  margin-top: 10px 0 4px;
  padding-top: 9px;
  border-top: 1px dashed var(--border);
}

.line.done .l-text {
  color: var(--success);
  font-weight: 700;
}

/* 「本段还在打」的占位提示 */
.line.waiting .l-text {
  color: var(--text-3);
  font-size: 12.5px;
  animation: pulse-dim 1.4s ease-in-out infinite;
}

@keyframes pulse-dim {
  50% {
    opacity: 0.4;
  }
}

/* 每次推理的分段标题 —— 让追加的日志一眼看出「这是新的一轮」 */
.line.sep {
  margin-top: 18px;
  padding-top: 11px;
  border-top: 1px dashed var(--border-strong);
}

.st-body > .line.sep:first-child {
  margin-top: 2px;
  padding-top: 0;
  border-top: none;
}

.line.sep .l-text {
  color: var(--text-3);
  font-size: 12px;
  letter-spacing: 0.4px;
}

/* 光标：青色发光方块 */
.caret {
  display: inline-block;
  width: 7px;
  height: 14px;
  margin-left: 2px;
  vertical-align: -2px;
  background: var(--accent);
  box-shadow: 0 0 10px var(--accent);
  animation: blink 1s steps(2, start) infinite;
}

@keyframes blink {
  50% {
    opacity: 0;
  }
}

/* ---------- 底部：一步步问 + 进度条 ---------- */
.st-foot {
  display: flex;
  flex-direction: column;
  flex: 0 0 auto;
  border-top: 1px solid var(--border);
  background: rgba(13, 18, 32, 0.92);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
}

/* --- 当前判断：概率条（全站唯一概率视图） --- */
.qa-judge {
  padding: 13px 20px 8px;
  border-bottom: 1px solid var(--border);
}

.qj-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 8px;
  margin-bottom: 6px;
}

.qj-kicker {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.5px;
  color: var(--accent);
  text-shadow: 0 0 14px var(--accent-soft);
}

.qj-note {
  font-size: 11.5px;
  color: var(--text-3);
}

.qj-row {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  appearance: none;
  font-family: inherit;
  text-align: left;
  background: none;
  border: none;
  padding: 4px 0;
  cursor: pointer;
}

.qj-row:hover .qj-name {
  color: var(--accent);
}

.qj-caret {
  flex: 0 0 auto;
  font-size: 11.5px;
  color: var(--accent);
}

/* ---- 推导（默认折叠，点开才占地方） ---- */
.qj-why {
  margin: 6px 0 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  max-height: 220px;
  overflow-y: auto;
}

.qjr + .qjr {
  margin-top: 8px;
}

.qjr-line {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
}

.qjr-id {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 700;
  color: var(--accent);
}

.qjr-expr {
  flex: 1 1 100%;
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.55;
  color: var(--text-2);
  word-break: break-all;
}

.qjr-meta {
  margin-top: 3px;
  font-size: 11.5px;
  color: var(--text-3);
}

.qjr-meta b {
  color: var(--text-2);
}

.qjr-sum {
  margin-top: 9px;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
  font-size: 12px;
  color: var(--text-2);
}

.qjr-sum b {
  color: var(--accent);
  font-weight: 700;
}

.qjr-note {
  margin-top: 7px;
  font-size: 11.5px;
  line-height: 1.65;
  color: var(--text-3);
}

.qjr-note b {
  color: var(--text-2);
  font-weight: 500;
}

.qj-name {
  flex: 0 1 auto;
  min-width: 0;
  font-size: 13px;
  color: var(--text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 概率条：霓虹渐变 + 光晕 */
.qj-bar {
  flex: 1 1 110px;
  height: 8px;
  border-radius: 999px;
  background: var(--surface-3);
  overflow: hidden;
  border: 1px solid var(--border);
}

.qj-bar i {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, var(--primary), var(--accent));
  border-radius: 999px;
  box-shadow: 0 0 12px var(--primary-glow);
  transition: width 0.5s cubic-bezier(0.22, 1, 0.36, 1);
}

.qj-pct {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  color: var(--accent);
}

/* --- 一步步问：浮层里唯一的回答入口 --- */
.st-qa {
  padding: 15px 20px 16px;
  border-bottom: 1px solid var(--border);
  background: linear-gradient(180deg, var(--primary-soft) 0%, transparent 82%);
  transition: opacity 0.18s ease;
}

/* 推理中：整块变淡 —— 让「别急着再点」这件事不需要用文字解释 */
.st-qa.busy {
  opacity: 0.62;
}

.st-qa.settled {
  background: linear-gradient(
    180deg,
    var(--success-soft, var(--surface-2)) 0%,
    transparent 82%
  );
}

.qa-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 9px;
  margin-bottom: 7px;
}

.qa-kicker {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.6px;
  color: var(--accent);
  flex: 0 0 auto;
}

.qa-kicker.done {
  color: var(--success);
}

.qa-sub {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  color: var(--text-3);
}

.qa-link {
  appearance: none;
  flex: 0 0 auto;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--accent);
  background: none;
  border: none;
  padding: 0;
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.qa-link:hover {
  color: var(--text);
}

/* 「先看结论」靠右收边，与左侧「下一步」标签拉开距离 */
.qa-head .qa-link.end {
  margin-left: auto;
}

/* 提问卡：编码 / 现象名 / 按钮收进一张带边框的卡里。
   之前是三个平级的 flex 子项（.qa-q 那一行），.qa-code 的胶囊背景紧贴着
   .qa-name 的文字，现象名被压成几乎不可见的暗色 —— 截图放大后确认：
   「POST提示CPU FAN Error」整行是黑的，只有字尾隐约透出。
   卡片化 + 现象名独占一行 + 提亮，彻底解决。 */
.qa-card {
  margin-top: 9px;
  padding: 13px 15px 14px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius);
  background: linear-gradient(
    160deg,
    rgba(34, 211, 238, 0.07) 0%,
    rgba(19, 25, 42, 0.55) 46%,
    rgba(19, 25, 42, 0.3) 100%
  );
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
}

.qa-card-top {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 7px;
}

/* 「请确认这一项实测结果」—— 一句提示，说明这个问题的性质 */
.qa-ask {
  font-size: 11.5px;
  color: var(--text-3);
  letter-spacing: 0.2px;
}

.qa-code {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 700;
  color: var(--accent);
  background: var(--accent-soft);
  border: 1px solid var(--accent);
  border-radius: 5px;
  padding: 1px 7px;
  text-shadow: 0 0 12px var(--accent-soft);
}

/* 现象名：全宽、高对比 —— 深色底上必须读得清 */
.qa-name {
  display: block;
  font-size: 16.5px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--text);
  overflow-wrap: anywhere;
}

.qa-acts {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  margin-top: 12px;
}

/* 成立 / 不成立 —— 柔底彩字 + 同色描边，悬停落成实色并发光。 */
.qa-btn {
  appearance: none;
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  line-height: 1;
  padding: 10px 26px;
  border-radius: 999px;
  border: 1px solid transparent;
  cursor: pointer;
  transition: color 0.15s ease, background 0.15s ease, border-color 0.15s ease,
    box-shadow 0.15s ease, transform 0.15s ease;
}

.qa-btn.y {
  color: var(--success);
  background: var(--success-soft);
  border-color: var(--success);
}

.qa-btn.y:hover:not(:disabled) {
  color: #06110c;
  background: var(--success);
  box-shadow: 0 0 22px -2px var(--success);
  transform: translateY(-1px);
}

.qa-btn.n {
  color: var(--danger);
  background: var(--danger-soft);
  border-color: var(--danger);
}

.qa-btn.n:hover:not(:disabled) {
  color: #180509;
  background: var(--danger);
  box-shadow: 0 0 22px -2px var(--danger);
  transform: translateY(-1px);
}

.qa-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

.qa-tip {
  font-size: 12px;
  color: var(--text-3);
}

/* 收敛态正文 */
.qa-verdict {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 9px;
  font-size: 13px;
}

.qa-lead {
  font-size: 12px;
  color: var(--text-3);
}

.qa-fault {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}

.qa-pct {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--accent);
}

/* --- 进度条 --- */
.st-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 10px;
  padding: 11px 20px;
  font-size: 13px;
  color: var(--text-3);
}

.ft-progress {
  font-family: var(--font-mono);
  flex: 0 0 auto;
  /* 吃掉剩余空间 → 右侧按钮群自动贴右 */
  margin-right: auto;
}

/* 就地标注完 → 直接在这里重推，不用回右栏找「开始推理」 */
.ft-run {
  appearance: none;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  color: #fff;
  background: linear-gradient(135deg, var(--primary), #6d5bff);
  border: none;
  border-radius: 999px;
  padding: 7px 15px;
  cursor: pointer;
  flex: 0 0 auto;
  white-space: nowrap;
  box-shadow: 0 3px 14px var(--primary-glow);
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}

.ft-run:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 6px 22px var(--primary-glow);
}

.ft-run:disabled {
  opacity: 0.6;
  cursor: default;
}
.ft-go {
  appearance: none;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  color: var(--accent);
  background: var(--accent-soft);
  border: 1px solid var(--accent);
  border-radius: 999px;
  padding: 7px 15px;
  cursor: pointer;
  flex: 0 0 auto;
  white-space: nowrap;
  transition: background 0.15s ease, color 0.15s ease;
}

.ft-go:hover {
  background: var(--accent);
  color: #041318;
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.25s ease;
}

.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>
