<script setup>
/**
 * MonitorPanel —— 右侧实时监控栏（驾驶舱布局的第四区）
 *
 * 存在的理由：旧版把「结论 / 概率 / 推理路径」全塞进一张大卡片里，
 * 用户看到的是「结果」，看不到「系统怎么跑的」。
 * 这一栏改成**遥测面板**：实时显示
 *   · 知识库规模（规则 / 现象 / 结论 / 类别）
 *   · 引擎状态（版本、索引规模、剪枝率）
 *   · 本次推理的实测数据（评估次数、轮次、命中数）
 *   · 当前候选结论的概率分布（带条形）
 *
 * 数据全部来自 /api/health 与最近一次推理结果，不是写死的假数字。
 */
import { computed } from 'vue'

import {
  backendOnline,
  meta,
  observedList,
  probs,
  result,
  stagedList,
} from '../stores/workspace'

/* ---------- 知识库规模 ---------- */
const kb = computed(() => {
  const m = meta.value || {}
  return [
    { k: '规则', v: m.rules ?? '—', tone: 'primary' },
    { k: '现象', v: m.symptoms ?? '—', tone: 'accent' },
    { k: '结论', v: m.conclusions ?? '—', tone: 'violet' },
    { k: '类别', v: (m.categories || []).length || '—', tone: 'muted' },
  ]
})

/* ---------- 引擎遥测 ---------- */
const engine = computed(() => {
  const m = meta.value || {}
  const p = m.prune || {}
  return [
    { k: '倒排索引', v: p.inverted_index ?? '—' },
    { k: '短规则', v: p.short_rules ?? '—' },
    { k: '链式规则', v: p.chain_rules ?? '—' },
  ]
})

/* ---------- 本次推理实测 ---------- */
const stats = computed(() => {
  const s = result.value?.stats
  if (!s) return null
  const rate = Math.round((s.prune_rate || 0) * 100)
  return {
    evaluated: s.evaluated ?? '—',
    naive: s.naive_scan_ops ?? '—',
    rate,
    rounds: s.rounds ?? 0,
    fired: result.value?.fired_count ?? 0,
    near: s.near_miss_hits ?? 0,
  }
})

/* ---------- 候选结论概率分布 ---------- */
const answers = computed(() => {
  const list = probs.value?.answers || []
  return list.slice(0, 5).map((a) => ({
    code: a.fault_code,
    name: a.fault_label || a.fault,
    pct: Math.round((a.probability ?? 0) * 100),
    strength: a.strength,
  }))
})

/* ---------- 标注进度 ---------- */
const evidence = computed(() => {
  const t = observedList.value.filter((o) => o.value === true).length
  const f = observedList.value.filter((o) => o.value === false).length
  return { true: t, false: f, staged: stagedList.value.length, total: observedList.value.length }
})

/** 进度条百分比 —— 单独算好，模板里直接给字符串 */
const evTruePct = computed(() =>
  evidence.value.total ? `${(evidence.value.true / evidence.value.total) * 100}%` : '0%'
)
const evFalsePct = computed(() =>
  evidence.value.total ? `${(evidence.value.false / evidence.value.total) * 100}%` : '0%'
)

/* 强度 → 颜色语义，跟思考流保持一致 */
const STRENGTH_TONE = {
  stage: 'primary',
  candidate: 'accent',
  locating: 'violet',
  exclusion: 'success',
  advice: 'warning',
  boundary: 'muted',
  other: 'muted',
}
</script>

<template>
  <aside class="monitor">
    <!-- 面板头 -->
    <div class="mo-head">
      <span class="mo-kicker">MONITOR</span>
      <span class="mo-dot" :class="backendOnline ? 'ok' : 'bad'" />
    </div>

    <!-- ① 知识库规模 -->
    <section class="mo-sec">
      <h3 class="mo-title">知识库</h3>
      <div class="mo-kb">
        <div v-for="x in kb" :key="x.k" class="mo-kb-item" :class="x.tone">
          <b>{{ x.v }}</b>
          <span>{{ x.k }}</span>
        </div>
      </div>
    </section>

    <!-- ② 引擎状态 -->
    <section class="mo-sec">
      <h3 class="mo-title">引擎索引</h3>
      <div class="mo-engine">
        <div v-for="x in engine" :key="x.k" class="mo-engine-row">
          <span>{{ x.k }}</span>
          <b>{{ x.v }}</b>
        </div>
      </div>
    </section>

    <!-- ③ 本次推理实测 -->
    <section class="mo-sec">
      <h3 class="mo-title">本次推理</h3>
      <template v-if="stats">
        <!-- 剪枝率环形指示 -->
        <div class="mo-prune">
          <div class="ring" :style="{ '--p': stats.rate }">
            <span class="ring-val">{{ stats.rate }}<i>%</i></span>
            <span class="ring-cap">剪枝率</span>
          </div>
          <div class="mo-prune-side">
            <div class="mo-prune-row">
              <span>实际评估</span>
              <b>{{ stats.evaluated }}</b>
            </div>
            <div class="mo-prune-row">
              <span>朴素扫描</span>
              <b class="faint">{{ stats.naive }}</b>
            </div>
            <div class="mo-prune-row">
              <span>推理轮次</span>
              <b>{{ stats.rounds }}</b>
            </div>
          </div>
        </div>

        <div class="mo-mini">
          <div class="mo-mini-item hit">
            <b>{{ stats.fired }}</b>
            <span>命中规则</span>
          </div>
          <div class="mo-mini-item near">
            <b>{{ stats.near }}</b>
            <span>接近命中</span>
          </div>
        </div>
      </template>
      <div v-else class="mo-empty">尚未推理 —— 标注现象后点「开始推理」</div>
    </section>

    <!-- ④ 候选结论概率分布 -->
    <section class="mo-sec">
      <h3 class="mo-title">候选结论概率</h3>
      <div v-if="answers.length" class="mo-answers">
        <div v-for="a in answers" :key="a.code" class="mo-answer">
          <div class="mo-answer-top">
            <span class="mo-answer-code">{{ a.code }}</span>
            <span class="mo-answer-name" :title="a.name">{{ a.name }}</span>
            <span class="mo-answer-pct">{{ a.pct }}%</span>
          </div>
          <div class="mo-answer-bar">
            <i :class="STRENGTH_TONE[a.strength] || 'muted'" :style="{ width: a.pct + '%' }" />
          </div>
        </div>
      </div>
      <div v-else class="mo-empty">暂无概率分布</div>
    </section>

    <!-- ⑤ 证据进度 -->
    <section class="mo-sec">
      <h3 class="mo-title">证据进度</h3>
      <div class="mo-ev">
        <div class="mo-ev-bar">
          <i class="y" :style="{ width: evTruePct }" />
          <i class="n" :style="{ width: evFalsePct }" />
        </div>
        <div class="mo-ev-legend">
          <span class="y">成立 {{ evidence.true }}</span>
          <span class="n">不成立 {{ evidence.false }}</span>
          <span class="s">待标注 {{ evidence.staged }}</span>
        </div>
      </div>
    </section>

    <!-- ⑥ 版本信息 -->
    <footer class="mo-foot">
      <span>{{ meta?.kb_version || '—' }}</span>
      <span class="dot-sep">·</span>
      <span>{{ meta?.overlay_version || '—' }}</span>
      <span class="dot-sep">·</span>
      <span>{{ meta?.engine_version || 'v2.0' }}</span>
    </footer>
  </aside>
</template>

<style scoped>
.monitor {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 16px 16px 18px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  box-shadow: var(--shadow-soft);
  overflow-y: auto;
}

/* ---------- 面板头 ---------- */
.mo-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 11px;
  border-bottom: 1px solid var(--border);
}

.mo-kicker {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 2px;
  color: var(--accent);
}

.mo-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}
.mo-dot.ok {
  background: var(--success);
  box-shadow: 0 0 8px var(--success);
}
.mo-dot.bad {
  background: var(--danger);
  box-shadow: 0 0 8px var(--danger);
}

/* ---------- 区块 ---------- */
.mo-sec {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.mo-title {
  margin: 0;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1.2px;
  color: var(--text-3);
  text-transform: uppercase;
  display: flex;
  align-items: center;
  gap: 7px;
}

.mo-title::before {
  content: '';
  width: 3px;
  height: 10px;
  border-radius: 2px;
  background: linear-gradient(180deg, var(--accent), var(--violet));
}

/* ---------- 知识库规模 ---------- */
.mo-kb {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 6px;
}

.mo-kb-item {
  padding: 9px 10px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 1px;
  transition: border-color 0.16s ease, transform 0.16s ease;
}

.mo-kb-item:hover {
  border-color: var(--border-strong);
  transform: translateY(-1px);
}

.mo-kb-item b {
  font-family: var(--font-mono);
  font-size: 18px;
  font-weight: 700;
  line-height: 1.15;
  color: var(--text);
}

.mo-kb-item span {
  font-size: 10.5px;
  color: var(--text-3);
}

.mo-kb-item.primary b {
  color: var(--primary);
}
.mo-kb-item.accent b {
  color: var(--accent);
}
.mo-kb-item.violet b {
  color: var(--violet);
}

/* ---------- 引擎索引 ---------- */
.mo-engine {
  display: flex;
  flex-direction: column;
  gap: 1px;
  border-radius: var(--radius-sm);
  overflow: hidden;
  border: 1px solid var(--border);
}

.mo-engine-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 7px 11px;
  background: var(--surface-2);
  font-size: 11.5px;
  color: var(--text-3);
}

.mo-engine-row b {
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 700;
  color: var(--accent);
}

/* ---------- 剪枝率环形 ---------- */
.mo-prune {
  display: flex;
  align-items: center;
  gap: 13px;
}

.ring {
  position: relative;
  flex: 0 0 auto;
  width: 74px;
  height: 74px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: conic-gradient(
    var(--accent) calc(var(--p) * 1%),
    var(--surface-3) 0
  );
  transition: background 0.6s cubic-bezier(0.22, 1, 0.36, 1);
}

/* 中间的洞 */
.ring::before {
  content: '';
  position: absolute;
  inset: 7px;
  border-radius: 50%;
  background: var(--surface-solid);
  border: 1px solid var(--border);
}

.ring-val {
  position: relative;
  font-family: var(--font-mono);
  font-size: 19px;
  font-weight: 700;
  color: var(--accent);
  line-height: 1;
  text-shadow: 0 0 16px var(--accent-soft);
}

.ring-val i {
  font-size: 10px;
  font-style: normal;
  margin-left: 1px;
}

.ring-cap {
  position: relative;
  position: absolute;
  bottom: 15px;
  font-size: 8.5px;
  color: var(--text-3);
  letter-spacing: 0.6px;
}

.mo-prune-side {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.mo-prune-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--text-3);
}

.mo-prune-row b {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--text);
}

.mo-prune-row b.faint {
  color: var(--text-3);
}

/* ---------- 小统计块 ---------- */
.mo-mini {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}

.mo-mini-item {
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.mo-mini-item b {
  font-family: var(--font-mono);
  font-size: 16px;
  font-weight: 700;
  line-height: 1.2;
}

.mo-mini-item span {
  font-size: 10.5px;
  color: var(--text-3);
}

.mo-mini-item.hit b {
  color: var(--success);
}
.mo-mini-item.near b {
  color: var(--warning);
}

.mo-empty {
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--text-3);
  padding: 12px;
  border-radius: var(--radius-sm);
  border: 1px dashed var(--border-strong);
  background: var(--surface-2);
}

/* ---------- 概率分布 ---------- */
.mo-answers {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.mo-answer-top {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-bottom: 4px;
}

.mo-answer-code {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  color: var(--accent);
  background: var(--accent-soft);
  border-radius: 4px;
  padding: 0 4px;
}

.mo-answer-name {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 11.5px;
  color: var(--text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mo-answer-pct {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 700;
  color: var(--text);
}

.mo-answer-bar {
  height: 5px;
  border-radius: 999px;
  background: var(--surface-3);
  overflow: hidden;
}

.mo-answer-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  transition: width 0.5s cubic-bezier(0.22, 1, 0.36, 1);
}

.mo-answer-bar i.primary {
  background: var(--primary);
  box-shadow: 0 0 8px var(--primary-glow);
}
.mo-answer-bar i.accent {
  background: var(--accent);
  box-shadow: 0 0 8px var(--accent);
}
.mo-answer-bar i.violet {
  background: var(--violet);
  box-shadow: 0 0 8px var(--violet);
}
.mo-answer-bar i.success {
  background: var(--success);
  box-shadow: 0 0 8px var(--success);
}
.mo-answer-bar i.warning {
  background: var(--warning);
  box-shadow: 0 0 8px var(--warning);
}
.mo-answer-bar i.muted {
  background: var(--text-3);
}

/* ---------- 证据进度 ---------- */
.mo-ev-bar {
  display: flex;
  height: 7px;
  border-radius: 999px;
  overflow: hidden;
  background: var(--surface-3);
  border: 1px solid var(--border);
}

.mo-ev-bar i {
  display: block;
  height: 100%;
  transition: width 0.4s ease;
}

.mo-ev-bar i.y {
  background: var(--success);
  box-shadow: 0 0 10px var(--success);
}
.mo-ev-bar i.n {
  background: var(--danger);
  box-shadow: 0 0 10px var(--danger);
}

.mo-ev-legend {
  display: flex;
  gap: 12px;
  margin-top: 6px;
  font-size: 10.5px;
  font-family: var(--font-mono);
}

.mo-ev-legend .y {
  color: var(--success);
}
.mo-ev-legend .n {
  color: var(--danger);
}
.mo-ev-legend .s {
  color: var(--warning);
}

/* ---------- 版本 ---------- */
.mo-foot {
  margin-top: auto;
  padding-top: 12px;
  border-top: 1px solid var(--border);
  display: flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--text-3);
  flex-wrap: wrap;
}

.dot-sep {
  opacity: 0.5;
}
</style>
