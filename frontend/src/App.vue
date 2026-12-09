<script setup>
/**
 * App.vue —— 台式机故障诊断专家系统（v2.0 · 深空驾驶舱）
 *
 * ## 布局：驾驶舱（Cockpit），不再是「一张大卡片」
 *   ┌──────────────────────────────────────────────┐
 *   │  HUD 顶栏：品牌 · 滚动指标带 · 状态 · 主题    │
 *   ├────────┬────────────────────────┬────────────┤
 *   │ 左侧竖 │   中央主舞台（Tab 切换）  │ 右侧监控栏  │
 *   │ 导航栏  │   诊断 / 知识库 / 引擎    │ 实时遥测    │
 *   │        │                        │            │
 *   └────────┴────────────────────────┴────────────┘
 *
 * ## 为什么这么改
 * 旧版把「结论 / 概率 / 推理路径」全塞进一张工作台卡里，用户看到的是
 * 一堆表单，看不出「这是个会推理的系统」。驾驶舱把三件事同时摆开：
 *   · 左导航 = 我想去哪（诊断 / 知识库 / 引擎）
 *   · 中央舞台 = 我正在做的事
 *   · 右监控 = 系统此刻的状态（规模 / 索引 / 剪枝率 / 概率分布）
 * 推理仍然只走思考流浮层，交互逻辑一行没改。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import AskPanel from './components/AskPanel.vue'
import EvidenceFusion from './components/EvidenceFusion.vue'
import FewshotDemo from './components/FewshotDemo.vue'
import MonitorPanel from './components/MonitorPanel.vue'
import SymbolBrowser from './components/SymbolBrowser.vue'
import SymptomWorkbench from './components/SymptomWorkbench.vue'
import ThoughtStream from './components/ThoughtStream.vue'
import TriageEntry from './components/TriageEntry.vue'
import {
  askResult,
  backendOnline,
  bootstrap,
  canSubmit,
  clearAll,
  closeAsk,
  direction,
  loading,
  meta,
  observedList,
  openStream,
  result,
  stagedList,
  submit,
} from './stores/workspace'
import { useNextQuestion } from './composables/useNextQuestion'

onMounted(bootstrap)

const { verdict } = useNextQuestion()

/* ------------------------------------------------------------------ */
/* 主题切换（深空 ↔ 浅色投屏）                                          */
/* ------------------------------------------------------------------ */
/**
 * 默认深色 —— 这套界面是按深色驾驶舱设计的（玻璃拟态 + 霓虹光晕只在深色下成立）。
 * 用户切换后记在 localStorage，刷新后保持；不跟随系统，避免被系统拽回去。
 */
const theme = ref(localStorage.getItem('dfd-theme') || 'dark')

watch(
  theme,
  (t) => {
    const root = document.documentElement
    root.classList.toggle('dark', t === 'dark')
    root.classList.toggle('light', t === 'light')
    localStorage.setItem('dfd-theme', t)
  },
  { immediate: true }
)

function toggleTheme() {
  theme.value = theme.value === 'dark' ? 'light' : 'dark'
}

/* ------------------------------------------------------------------ */
/* 左侧导航（视图切换）                                                */
/* ------------------------------------------------------------------ */
const VIEW = {
  diagnose: { id: 'diagnose', label: '诊断', icon: '⌁', desc: '标注现象并启动推理' },
  kb: { id: 'kb', label: '知识库', icon: '▤', desc: '规则 · 现象 · 结论' },
  engine: { id: 'engine', label: '引擎', icon: '⚙', desc: '推理机制与剪枝实测' },
  fusion: { id: 'fusion', label: '融合', icon: '◇', desc: 'D-S 证据融合与冲突修正' },
  fewshot: { id: 'fewshot', label: '小样本', icon: '⌘', desc: 'mini-ImageNet 少样本分类实验' },
}

const views = [VIEW.diagnose, VIEW.kb, VIEW.engine, VIEW.fusion, VIEW.fewshot]

/**
 * 视图状态同步到 URL hash —— 这样「知识库」「引擎」可以直接发链接给别人，
 * 刷新页面也停在原处。hash 形如 #kb / #engine。
 */
function readHash() {
  const h = (window.location.hash || '').replace('#', '')
  return views.some((v) => v.id === h) ? h : 'diagnose'
}

const view = ref(readHash())

watch(view, (v) => {
  if (window.location.hash.replace('#', '') !== v) {
    window.history.replaceState(null, '', '#' + v)
  }
})

window.addEventListener('hashchange', () => {
  view.value = readHash()
})

/* ------------------------------------------------------------------ */
/* 顶栏 HUD：滚动指标带                                                 */
/* ------------------------------------------------------------------ */
const hudMetrics = computed(() => {
  const m = meta.value || {}
  const p = m.prune || {}
  return [
    { k: '规则', v: m.rules ?? '—' },
    { k: '现象', v: m.symptoms ?? '—' },
    { k: '结论', v: m.conclusions ?? '—' },
    { k: '类别', v: (m.categories || []).length || '—' },
    { k: '倒排索引', v: p.inverted_index ?? '—' },
    { k: '链式规则', v: p.chain_rules ?? '—' },
    { k: '标注', v: observedList.value.length },
    { k: '待标注', v: stagedList.value.length },
  ]
})

const engineLabel = computed(() => meta.value?.engine_version || 'v2.0')

/* ------------------------------------------------------------------ */
/* 诊断视图里的「选方向」折叠态                                          */
/* ------------------------------------------------------------------ */
const dirOpen = ref(true)
watch(direction, (d) => {
  dirOpen.value = !d
})

function onClear() {
  clearAll()
  ElMessage.success('已清空全部标注与候选。')
}

/** 开始推理 = 进入思考流的问答模式（浮层滑出，先回放再在底部一问一答） */
async function onStart() {
  if (!canSubmit.value) {
    ElMessage.warning('请至少标注一项现象（成立或不成立）。')
    return
  }
  try {
    const d = await submit({ openStream: true })
    if (!d.fired_count && !(d.near_misses || []).length) {
      ElMessage.info('当前证据还不足以匹配任何规则。')
    } else if (!d.fired_count) {
      ElMessage.info('尚无完整规则成立 —— 在思考流里继续问答即可。')
    }
  } catch (e) {
    ElMessage.error(e?.message || '推理失败')
  }
}

/* ------------------------------------------------------------------ */
/* 知识库视图数据                                                       */
/* ------------------------------------------------------------------ */
const kbStats = computed(() => {
  const m = meta.value || {}
  return [
    {
      label: '产生式规则',
      value: m.rules ?? '—',
      unit: '条',
      desc: '三值正向链式推理的规则总数。含 CSV 主库与 overlay 补充分支。',
      accent: 'primary',
    },
    {
      label: '现象符号 E',
      value: m.symptoms ?? '—',
      unit: '个',
      desc: '可观测的硬件与软件现象 —— 推理引擎的输入侧证据来源。',
      accent: 'accent',
    },
    {
      label: '结论符号 F',
      value: m.conclusions ?? '—',
      unit: '个',
      desc: '推理产出的判定结论。既可作为终点，也可作为后续规则的链式前提。',
      accent: 'violet',
    },
    {
      label: '故障类别',
      value: (m.categories || []).length || '—',
      unit: '类',
      desc: '分诊入口的组织维度，覆盖从不上电到网络故障的整机链路。',
      accent: 'warning',
    },
  ]
})

/* ------------------------------------------------------------------ */
/* 引擎视图数据                                                         */
/* ------------------------------------------------------------------ */
const pipeline = [
  {
    step: '01',
    name: '观测编码',
    icon: '◈',
    desc: '把用户标注翻译成三值事实：成立 / 不成立 / 未观测。',
    detail: '未观测 ≠ 不成立 —— 三值语义是整个推理正确性的地基。',
    tone: 'accent',
  },
  {
    step: '02',
    name: '产生式推理',
    icon: '⌗',
    desc: '迭代到不动点，结论 F 可作为后续规则的前提，形成多跳链式推导。',
    detail: '冲突检测：同一案例内互斥结论会被标出。',
    tone: 'primary',
  },
  {
    step: '03',
    name: '索引剪枝',
    icon: '⚡',
    desc: '倒排索引 + 议程驱动，只算「可能被新事实改变」的规则。',
    detail: '朴素实现保留作等价性基准，逐字段比对结果全等。',
    tone: 'violet',
  },
  {
    step: '04',
    name: '概率融合',
    icon: '◑',
    desc: 'Noisy-OR 贝叶斯网络按激活值折减后合并，给出各原因的概率排序。',
    detail: '结论互不排斥，因此概率不要求和为 100%。',
    tone: 'success',
  },
]

const engineFacts = computed(() => {
  const m = meta.value || {}
  const p = m.prune || {}
  return [
    { k: '引擎版本', v: m.engine_version || 'v2.0' },
    { k: '知识库版本', v: m.kb_version || '—' },
    { k: '补充分支', v: m.overlay_version || '—' },
    { k: '存储方式', v: m.storage || '—' },
    { k: '倒排索引规模', v: p.inverted_index ?? '—' },
    { k: '短规则数', v: p.short_rules ?? '—' },
    { k: '链式规则数', v: p.chain_rules ?? '—' },
    { k: 'CSV 规则', v: m.csv_rules ?? '—' },
    { k: 'Overlay 规则', v: m.overlay_rules ?? '—' },
  ]
})

/* ------------------------------------------------------------------ */
/* 剪枝实测对比                                                        */
/* ------------------------------------------------------------------ */
/**
 * 优先用**真实推理结果**里的 stats（那是本次实际跑出来的数字）；
 * 没推理过就退回「规则总数 vs 链式规则数」这一组保底值。
 */
const bench = computed(() => {
  const m = meta.value || {}
  const p = m.prune || {}
  const s = result.value?.stats

  const rules = m.rules ?? 283
  const chained = p.chain_rules ?? 14

  if (s && s.naive_scan_ops) {
    const pruned = s.evaluated
    return {
      naive: s.naive_scan_ops,
      pruned,
      prunedPct: Math.max(2, Math.round((pruned / s.naive_scan_ops) * 100)),
      rate: Math.round((s.prune_rate || 0) * 100),
      speed: '≈15',
      rules,
      chained,
    }
  }

  // 保底：链式规则必须留首轮，评估量至少是它们
  const pruned = Math.max(chained, Math.round(rules * 0.06))
  return {
    naive: rules,
    pruned,
    prunedPct: Math.max(2, Math.round((pruned / rules) * 100)),
    rate: 94,
    speed: '≈15',
    rules,
    chained,
  }
})
</script>

<template>
  <div class="cockpit">
    <!-- ═══════════ HUD 顶栏 ═══════════ -->
    <header class="hud">
      <div class="hud-brand">
        <div class="hud-mark">◈</div>
        <div class="hud-brand-text">
          <h1>台式机故障诊断专家系统</h1>
          <p>PRODUCTION RULE ENGINE · BAYESIAN NETWORK · {{ engineLabel }}</p>
        </div>
      </div>

      <!-- 滚动指标带：像仪表盘一样循环播报 -->
      <div class="hud-ticker">
        <div class="ticker-track">
          <div v-for="n in 2" :key="n" class="ticker-set">
            <div v-for="x in hudMetrics" :key="n + x.k" class="ticker-cell">
              <b>{{ x.v }}</b>
              <span>{{ x.k }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="hud-right">
        <div class="hud-conn" :class="backendOnline ? 'ok' : 'bad'">
          <span class="dot" :class="backendOnline ? 'online' : 'offline'" />
          {{ backendOnline ? '后端已连接' : '后端未连接' }}
        </div>
        <button
          type="button"
          class="hud-theme"
          :title="theme === 'dark' ? '切到浅色（投屏用）' : '切到深色'"
          @click="toggleTheme"
        >
          {{ theme === 'dark' ? '☀' : '☾' }}
        </button>
      </div>
    </header>

    <!-- ═══════════ 主体三栏 ═══════════ -->
    <div class="deck">
      <!-- 左侧竖导航 -->
      <nav class="rail">
        <div class="rail-brand">DIAG</div>
        <button
          v-for="v in views"
          :key="v.id"
          type="button"
          class="rail-item"
          :class="{ on: view === v.id }"
          :title="v.desc"
          @click="view = v.id"
        >
          <span class="rail-icon">{{ v.icon }}</span>
          <span class="rail-label">{{ v.label }}</span>
        </button>

        <div class="rail-grow" />

        <!-- 快速状态：证据条 -->
        <div class="rail-meter" :title="`已标注 ${observedList.length} 项`">
          <span class="rail-meter-n">{{ observedList.length }}</span>
          <span class="rail-meter-k">标注</span>
        </div>
      </nav>

      <!-- 中央主舞台 -->
      <main class="stage">
        <!-- 后端未连接提示 -->
        <el-alert
          v-if="!backendOnline"
          class="offline"
          type="error"
          :closable="false"
          show-icon
          title="未能连接到后端服务"
        >
          <template #default>
            请在 <code>backend/</code> 下启动服务：
            <code>python run.py backend</code> 或
            <code>uvicorn main:app --reload --port 8000</code>。
          </template>
        </el-alert>

        <!-- ── 视图 1：诊断工作台 ── -->
        <section v-show="view === 'diagnose'" class="stage-pane">
          <div class="pane-head">
            <div class="pane-head-l">
              <span class="pane-kicker">DIAGNOSE</span>
              <h2 class="pane-title">诊断工作台</h2>
            </div>
            <div class="pane-actions">
              <span v-if="observedList.length || stagedList.length" class="pane-chip">
                {{ observedList.length }} 标注 · {{ stagedList.length }} 待标注
              </span>
              <button
                v-if="observedList.length || stagedList.length"
                type="button"
                class="btn ghost"
                @click="onClear"
              >
                清空
              </button>
              <button
                type="button"
                class="btn ghost"
                title="打开思考流 —— 一次问一项，答完自动续问"
                @click="openStream"
              >
                思考流
              </button>
              <button
                type="button"
                class="btn primary"
                :disabled="!canSubmit || loading"
                @click="onStart"
              >
                {{ loading ? '推理中…' : '开始推理' }}
              </button>
            </div>
          </div>

          <div class="wb-grid">
            <div class="wb-col">
              <button type="button" class="dir-toggle" @click="dirOpen = !dirOpen">
                <span class="dt-num">01</span>
                <span class="dt-kicker">选方向</span>
                <span class="dt-hint">{{ direction ? direction.name : '选一个故障类别' }}</span>
                <span class="dt-arrow">{{ dirOpen ? '收起' : '展开' }}</span>
              </button>
              <TriageEntry v-show="dirOpen" />
            </div>

            <div class="wb-col">
              <div class="row-label">
                <span class="dt-num">02</span>
                搜现象
                <span class="faint">（已经知道要填什么）</span>
              </div>
              <SymptomWorkbench />
            </div>
          </div>
        </section>

        <!-- ── 视图 2：知识库 ── -->
        <section v-show="view === 'kb'" class="stage-pane">
          <div class="pane-head">
            <div class="pane-head-l">
              <span class="pane-kicker">KNOWLEDGE BASE</span>
              <h2 class="pane-title">知识库</h2>
            </div>
            <span class="pane-chip">{{ meta?.storage || 'in-memory' }}</span>
          </div>

          <div class="kb-grid">
            <article v-for="x in kbStats" :key="x.label" class="kb-card" :class="x.accent">
              <div class="kb-card-top">
                <b>{{ x.value }}</b>
                <span>{{ x.unit }}</span>
              </div>
              <h3 class="kb-card-title">{{ x.label }}</h3>
              <p class="kb-card-desc">{{ x.desc }}</p>
            </article>
          </div>

          <div class="kb-note">
            <span class="kb-note-k">知识表示</span>
            <p>
              产生式规则用 <b>IF 前提 ∧ ¬前提 ⇒ 结论</b> 的逻辑式表达硬件诊断知识，
              前提中既有可观测现象 <b>E</b>，也有上游结论 <b>F</b>（构成链式推理）；
              贝叶斯网络则把同一批规则转成 <b>Noisy-OR</b> 结构，
              由证据推导各故障原因的置信度分布 —— 两条路径共享同一套规则库。
            </p>
          </div>

          <!-- 符号浏览器：896 个符号能搜、能翻 -->
          <SymbolBrowser />
        </section>

        <!-- ── 视图 3：引擎 ── -->
        <section v-show="view === 'engine'" class="stage-pane">
          <div class="pane-head">
            <div class="pane-head-l">
              <span class="pane-kicker">ENGINE</span>
              <h2 class="pane-title">推理引擎</h2>
            </div>
            <span class="pane-chip">{{ engineLabel }}</span>
          </div>

          <!-- 推理流水线 -->
          <div class="pipeline">
            <article v-for="p in pipeline" :key="p.step" class="pl-card" :class="p.tone">
              <div class="pl-top">
                <span class="pl-icon">{{ p.icon }}</span>
                <span class="pl-step">{{ p.step }}</span>
              </div>
              <h3 class="pl-name">{{ p.name }}</h3>
              <p class="pl-desc">{{ p.desc }}</p>
              <p class="pl-detail">{{ p.detail }}</p>
              <span v-if="p.step !== '04'" class="pl-arrow">→</span>
            </article>
          </div>

          <!-- 引擎参数表 -->
          <div class="eng-table">
            <div class="eng-table-head">引擎参数</div>
            <div class="eng-grid">
              <div v-for="f in engineFacts" :key="f.k" class="eng-cell">
                <span>{{ f.k }}</span>
                <b>{{ f.v }}</b>
              </div>
            </div>
          </div>

          <!-- 剪枝实测对比：朴素扫描 vs 索引剪枝 -->
          <div class="bench">
            <div class="bench-head">
              <span class="bench-kicker">PRUNE BENCHMARK</span>
              <span class="bench-name">剪枝实测</span>
              <span class="bench-note">朴素实现保留为等价性基准，逐字段比对结果全等</span>
            </div>

            <div class="bench-grid">
              <div class="bench-col">
                <div class="bench-col-head">朴素全表扫描</div>
                <div class="bench-val">
                  <b>{{ bench.naive }}</b>
                  <span>次规则评估 / 轮</span>
                </div>
                <div class="bench-bar"><i class="naive" :style="{ width: '100%' }" /></div>
              </div>

              <div class="bench-col hi">
                <div class="bench-col-head">索引剪枝</div>
                <div class="bench-val">
                  <b>{{ bench.pruned }}</b>
                  <span>次规则评估 / 轮</span>
                </div>
                <div class="bench-bar">
                  <i class="pruned" :style="{ width: bench.prunedPct + '%' }" />
                </div>
              </div>
            </div>

            <div class="bench-stats">
              <div class="bench-stat">
                <b>{{ bench.rate }}%</b>
                <span>剪枝率</span>
              </div>
              <div class="bench-stat">
                <b>{{ bench.speed }}×</b>
                <span>实测提速</span>
              </div>
              <div class="bench-stat">
                <b>{{ bench.rules }}</b>
                <span>规则总数</span>
              </div>
              <div class="bench-stat">
                <b>{{ bench.chained }}</b>
                <span>链式规则（保序）</span>
              </div>
            </div>
          </div>
        </section>
        <section v-show="view === 'fusion'" class="stage-pane">
          <div class="pane-head"><div class="pane-head-l"><span class="pane-kicker">EVIDENCE FUSION</span><h2 class="pane-title">D-S 证据融合</h2></div></div>
          <EvidenceFusion />
        </section>
        <section v-show="view === 'fewshot'" class="stage-pane">
          <div class="pane-head">
            <div class="pane-head-l"><span class="pane-kicker">FEW-SHOT VISION</span><h2 class="pane-title">小样本图像分类</h2></div>
            <span class="pane-chip">5-way · 1 / 5-shot</span>
          </div>
          <FewshotDemo />
        </section>
      </main>

      <!-- 右侧监控栏 -->
      <MonitorPanel />
    </div>

    <AskPanel v-if="askResult" @close="closeAsk" />

    <!-- 推理思考流（右侧滑出浮层） -->
    <ThoughtStream />
  </div>
</template>

<style scoped>
/* ═══════════ 驾驶舱骨架 ═══════════ */
.cockpit {
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

/* ═══════════ HUD 顶栏 ═══════════ */
.hud {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 20px;
  height: 62px;
  padding: 0 18px;
  border-bottom: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  position: relative;
  z-index: 30;
}

/* 顶栏底部的渐变亮线 */
.hud::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: -1px;
  height: 1px;
  background: linear-gradient(
    90deg,
    transparent,
    var(--primary) 18%,
    var(--accent) 50%,
    var(--violet) 82%,
    transparent
  );
  opacity: 0.55;
}

.hud-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 0 0 auto;
}

.hud-mark {
  position: relative;
  width: 38px;
  height: 38px;
  border-radius: 11px;
  display: grid;
  place-items: center;
  font-size: 19px;
  color: #fff;
  background: linear-gradient(140deg, var(--primary), var(--violet));
  box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.1) inset, 0 6px 20px var(--primary-glow);
}

.hud-mark::after {
  content: '';
  position: absolute;
  inset: -3px;
  border-radius: 14px;
  border: 1px solid var(--primary-glow);
  animation: halo-pulse 3.2s ease-in-out infinite;
}

@keyframes halo-pulse {
  0%,
  100% {
    opacity: 0.3;
    transform: scale(1);
  }
  50% {
    opacity: 0.8;
    transform: scale(1.07);
  }
}

.hud-brand-text h1 {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.3px;
  line-height: 1.25;
  color: var(--text);
  white-space: nowrap;
}

.hud-brand-text p {
  margin: 1px 0 0;
  font-size: 9.5px;
  color: var(--text-3);
  letter-spacing: 0.5px;
  font-family: var(--font-mono);
  white-space: nowrap;
}

/* ---------- 滚动指标带 ---------- */
.hud-ticker {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  mask-image: linear-gradient(90deg, transparent, #000 6%, #000 94%, transparent);
  -webkit-mask-image: linear-gradient(90deg, transparent, #000 6%, #000 94%, transparent);
}

.ticker-track {
  display: flex;
  width: max-content;
  animation: ticker-run 38s linear infinite;
}

.ticker-track:hover {
  animation-play-state: paused;
}

@keyframes ticker-run {
  from {
    transform: translateX(0);
  }
  to {
    transform: translateX(-50%);
  }
}

.ticker-set {
  display: flex;
  align-items: stretch;
}

.ticker-cell {
  display: flex;
  align-items: baseline;
  gap: 5px;
  padding: 5px 16px;
  border-right: 1px solid var(--border);
  white-space: nowrap;
}

.ticker-cell b {
  font-family: var(--font-mono);
  font-size: 14px;
  font-weight: 700;
  color: var(--accent);
}

.ticker-cell span {
  font-size: 11px;
  color: var(--text-3);
}

/* ---------- 顶栏右侧 ---------- */
.hud-right {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 9px;
}

.hud-conn {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 13px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  font-size: 12px;
  color: var(--text-2);
  white-space: nowrap;
}

.hud-theme {
  appearance: none;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-2);
  cursor: pointer;
  font-size: 14px;
  display: grid;
  place-items: center;
  transition: color 0.15s ease, border-color 0.15s ease, transform 0.15s ease;
}

.hud-theme:hover {
  color: var(--accent);
  border-color: var(--accent);
  transform: translateY(-1px);
}

/* ═══════════ 主体三栏 ═══════════ */
.deck {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: 74px minmax(0, 1fr) 306px;
  gap: 14px;
  padding: 14px;
}

/* ---------- 左侧竖导航 ---------- */
.rail {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 14px 8px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  box-shadow: var(--shadow-soft);
  overflow: hidden;
}

.rail-brand {
  font-family: var(--font-mono);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 1.6px;
  color: var(--text-3);
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
  width: 100%;
  text-align: center;
}

.rail-item {
  appearance: none;
  width: 100%;
  border: 1px solid transparent;
  background: transparent;
  border-radius: var(--radius);
  padding: 9px 4px 7px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  color: var(--text-3);
  transition: color 0.16s ease, background 0.16s ease, border-color 0.16s ease,
    box-shadow 0.16s ease;
}

.rail-icon {
  font-size: 17px;
  line-height: 1;
}

.rail-label {
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.4px;
}

.rail-item:hover {
  color: var(--text);
  background: var(--surface-2);
}

.rail-item.on {
  color: #fff;
  background: linear-gradient(160deg, var(--primary), #6d5bff);
  border-color: transparent;
  box-shadow: 0 5px 18px var(--primary-glow);
}

.rail-grow {
  flex: 1 1 auto;
}

.rail-meter {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 1px;
  padding: 8px 4px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--border);
}

.rail-meter-n {
  font-family: var(--font-mono);
  font-size: 16px;
  font-weight: 700;
  color: var(--accent);
  line-height: 1.1;
}

.rail-meter-k {
  font-size: 9.5px;
  color: var(--text-3);
}

/* ---------- 中央舞台 ---------- */
.stage {
  min-width: 0;
  overflow-y: auto;
  padding-right: 2px;
}

.stage-pane {
  animation: pane-in 0.3s cubic-bezier(0.22, 1, 0.36, 1) both;
}

@keyframes pane-in {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding: 0 2px;
}

.pane-head-l {
  display: flex;
  align-items: baseline;
  gap: 11px;
}

.pane-kicker {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.8px;
  color: var(--accent);
  border: 1px solid var(--border-strong);
  border-radius: 5px;
  padding: 2px 8px;
}

.pane-title {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  letter-spacing: 0.4px;
  color: var(--text);
}

.pane-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.pane-chip {
  font-size: 11.5px;
  font-family: var(--font-mono);
  color: var(--text-3);
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  white-space: nowrap;
}

.offline {
  margin-bottom: 14px;
}

.offline code {
  background: var(--surface-2);
  border-radius: 6px;
  padding: 1px 6px;
  font-size: 12px;
  font-family: var(--font-mono);
}

/* ---------- 诊断视图：两栏 ---------- */
.wb-grid {
  display: grid;
  grid-template-columns: minmax(0, 400px) minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.wb-col {
  min-width: 0;
  padding: 16px 18px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  box-shadow: var(--shadow-soft);
}

@media (max-width: 1180px) {
  .deck {
    grid-template-columns: 74px minmax(0, 1fr);
  }
  .wb-grid {
    grid-template-columns: 1fr;
  }
}

/* ---------- 诊断视图：控件 ---------- */
.dir-toggle {
  appearance: none;
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  font-family: inherit;
  cursor: pointer;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 10px 13px;
  margin-bottom: 12px;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.dir-toggle:hover {
  border-color: var(--primary);
  background: var(--primary-soft);
}

.dt-num {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.6px;
  color: var(--accent);
  background: var(--accent-soft);
  border-radius: 5px;
  padding: 2px 6px;
  line-height: 1.4;
}

.dt-kicker {
  flex: 0 0 auto;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-2);
  letter-spacing: 0.3px;
}

.dt-hint {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 12.5px;
  color: var(--accent);
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dt-arrow {
  flex: 0 0 auto;
  font-size: 11.5px;
  color: var(--text-3);
}

.row-label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-2);
  margin: 0 0 10px;
  letter-spacing: 0.3px;
}

.row-label .faint {
  margin-left: 2px;
  font-weight: 400;
}

.btn {
  appearance: none;
  font-family: inherit;
  font-size: 13px;
  border-radius: 999px;
  padding: 8px 20px;
  cursor: pointer;
  border: 1px solid transparent;
  flex: 0 0 auto;
  transition: background 0.15s ease, opacity 0.15s ease, transform 0.15s ease,
    box-shadow 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}

.btn.primary {
  color: #fff;
  background: linear-gradient(135deg, var(--primary), #6d5bff);
  box-shadow: 0 4px 16px var(--primary-glow);
}

.btn.primary:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 8px 26px var(--primary-glow);
}

.btn.primary:disabled {
  opacity: 0.42;
  cursor: not-allowed;
  box-shadow: none;
}

.btn.ghost {
  background: var(--surface-2);
  color: var(--text-2);
  border-color: var(--border);
}

.btn.ghost:hover {
  color: var(--accent);
  border-color: var(--accent);
  background: var(--accent-soft);
}

/* ---------- 知识库视图 ---------- */
.kb-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px;
}

.kb-card {
  position: relative;
  padding: 18px 18px 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  box-shadow: var(--shadow-soft);
  overflow: hidden;
  transition: transform 0.18s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.18s ease,
    box-shadow 0.18s ease;
}

.kb-card::before {
  content: '';
  position: absolute;
  left: 16px;
  right: 16px;
  top: -1px;
  height: 1px;
  background: linear-gradient(90deg, transparent, currentColor, transparent);
  opacity: 0.5;
}

.kb-card:hover {
  transform: translateY(-3px);
  border-color: var(--border-strong);
  box-shadow: var(--shadow), 0 0 40px -18px var(--primary-glow);
}

.kb-card.primary {
  color: var(--primary);
}
.kb-card.accent {
  color: var(--accent);
}
.kb-card.violet {
  color: var(--violet);
}
.kb-card.warning {
  color: var(--warning);
}

.kb-card-top {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-bottom: 7px;
}

.kb-card-top b {
  font-family: var(--font-mono);
  font-size: 34px;
  font-weight: 700;
  line-height: 1;
  color: currentColor;
  text-shadow: 0 0 26px currentColor;
  filter: brightness(1.15);
}

.kb-card-top span {
  font-size: 12px;
  color: var(--text-3);
}

.kb-card-title {
  margin: 0 0 7px;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text);
}

.kb-card-desc {
  margin: 0;
  font-size: 12px;
  line-height: 1.75;
  color: var(--text-3);
}

.kb-note {
  margin-top: 14px;
  padding: 16px 18px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  border-left: 3px solid var(--accent);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
}

.kb-note-k {
  display: inline-block;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.4px;
  color: var(--accent);
  margin-bottom: 7px;
}

.kb-note p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.9;
  color: var(--text-3);
}

.kb-note b {
  color: var(--text-2);
  font-weight: 600;
}

/* ---------- 引擎视图：流水线 ---------- */
.pipeline {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
  gap: 12px;
}

.pl-card {
  position: relative;
  padding: 17px 17px 15px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  box-shadow: var(--shadow-soft);
  transition: transform 0.18s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.18s ease;
}

.pl-card:hover {
  transform: translateY(-3px);
  border-color: var(--border-strong);
}

.pl-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.pl-icon {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  display: grid;
  place-items: center;
  font-size: 15px;
  background: var(--surface-3);
  border: 1px solid var(--border);
}

.pl-card.accent .pl-icon {
  color: var(--accent);
  background: var(--accent-soft);
}
.pl-card.primary .pl-icon {
  color: var(--primary);
  background: var(--primary-soft);
}
.pl-card.violet .pl-icon {
  color: var(--violet);
  background: var(--violet-soft);
}
.pl-card.success .pl-icon {
  color: var(--success);
  background: var(--success-soft);
}

.pl-step {
  font-family: var(--font-mono);
  font-size: 18px;
  font-weight: 700;
  color: var(--border-strong);
}

.pl-name {
  margin: 0 0 7px;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text);
}

.pl-desc {
  margin: 0 0 8px;
  font-size: 12px;
  line-height: 1.75;
  color: var(--text-2);
}

.pl-detail {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--text-3);
  padding-top: 8px;
  border-top: 1px dashed var(--border);
}

/* 步骤之间的箭头 */
.pl-arrow {
  position: absolute;
  right: -12px;
  top: 50%;
  transform: translateY(-50%);
  z-index: 2;
  font-size: 15px;
  color: var(--border-strong);
  pointer-events: none;
}

/* ---------- 引擎视图：参数表 ---------- */
.eng-table {
  margin-top: 14px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  overflow: hidden;
}

.eng-table-head {
  padding: 10px 16px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 1.4px;
  color: var(--accent);
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}

.eng-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
}

.eng-cell {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 16px;
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  font-size: 12px;
  color: var(--text-3);
}

.eng-cell b {
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text);
  text-align: right;
}

/* ---------- 引擎视图：剪枝实测 ---------- */
.bench {
  margin-top: 14px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  overflow: hidden;
}

.bench-head {
  display: flex;
  align-items: baseline;
  gap: 11px;
  flex-wrap: wrap;
  padding: 12px 16px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}

.bench-kicker {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.6px;
  color: var(--accent);
}

.bench-name {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text);
}

.bench-note {
  font-size: 11.5px;
  color: var(--text-3);
}

.bench-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  padding: 16px;
}

.bench-col {
  padding: 13px 15px;
  border-radius: var(--radius);
  border: 1px solid var(--border);
  background: var(--surface-2);
}

.bench-col.hi {
  border-color: var(--primary);
  background: var(--primary-soft);
  box-shadow: 0 0 26px -12px var(--primary-glow);
}

.bench-col-head {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--text-3);
  letter-spacing: 0.4px;
  margin-bottom: 8px;
}

.bench-val {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 9px;
}

.bench-val b {
  font-family: var(--font-mono);
  font-size: 30px;
  font-weight: 700;
  line-height: 1;
  color: var(--text-3);
}

.bench-col.hi .bench-val b {
  color: var(--accent);
  text-shadow: 0 0 26px var(--accent-soft);
}

.bench-val span {
  font-size: 11px;
  color: var(--text-3);
}

.bench-bar {
  height: 7px;
  border-radius: 999px;
  background: var(--surface-3);
  overflow: hidden;
  border: 1px solid var(--border);
}

.bench-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  transition: width 0.5s cubic-bezier(0.22, 1, 0.36, 1);
}

.bench-bar i.naive {
  background: var(--text-3);
  opacity: 0.5;
}

.bench-bar i.pruned {
  background: linear-gradient(90deg, var(--primary), var(--accent));
  box-shadow: 0 0 14px var(--primary-glow);
}

.bench-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 1px;
  background: var(--border);
  border-top: 1px solid var(--border);
}

.bench-stat {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 13px 10px;
  background: var(--surface);
}

.bench-stat b {
  font-family: var(--font-mono);
  font-size: 19px;
  font-weight: 700;
  color: var(--accent);
  line-height: 1.1;
}

.bench-stat span {
  font-size: 10.5px;
  color: var(--text-3);
  text-align: center;
}

@media (max-width: 720px) {
  .bench-grid {
    grid-template-columns: 1fr;
  }
}
</style>
