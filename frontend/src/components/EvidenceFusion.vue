<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { getDSModel, runDS } from '../api/diagnose'
import { observed } from '../stores/workspace'

const sensors = ref([])
const values = reactive({})
const reliabilities = reactive({})
const result = ref(null)
const busy = ref(false)
const error = ref('')
const inputOrigin = ref('手动实验输入')
let requestId = 0
const pct = (x) => x == null ? '未定义' : (100 * x).toFixed(1) + '%'
const comparisons = computed(() => result.value ? [
  { name: '标准 Dempster', value: result.value.standard },
  { name: '仅可靠度折扣', value: result.value.discounted },
  { name: '折扣 + Yager', value: result.value.robust },
] : [])

async function calculate() {
  const id = ++requestId
  busy.value = true
  error.value = ''
  const evidences = Object.fromEntries(Object.entries(values)
    .filter(([, v]) => v !== 'unknown').map(([k, v]) => [k, v === 'yes']))
  try {
    const data = await runDS(evidences, { ...reliabilities })
    if (id === requestId) result.value = data
  } catch (e) {
    if (id === requestId) { error.value = e.message; result.value = null }
  } finally {
    if (id === requestId) busy.value = false
  }
}
function preset(kind) {
  for (const key of Object.keys(values)) delete values[key]
  for (const sensor of sensors.value) {
    values[sensor.code] = kind === 'unknown' ? 'unknown' :
      kind === 'conflict' && sensor.source !== 'memory_test' ? 'no' : 'yes'
    reliabilities[sensor.source] = sensor.reliability
  }
  values.E133 = kind === 'agreement' ? 'yes' : 'unknown'
  inputOrigin.value = kind === 'unknown' ? '空证据' : '仿真示例，不代表实机检测'
  calculate()
}
function importObserved() {
  for (const key of Object.keys(values)) delete values[key]
  for (const [code, value] of Object.entries(observed)) values[code] = value ? 'yes' : 'no'
  inputOrigin.value = '诊断工作台已标注证据'
  calculate()
}
onMounted(async () => {
  try {
    sensors.value = (await getDSModel()).sensors
    preset('unknown')
  } catch (e) { error.value = e.message }
})
</script>

<template>
  <div class="fusion">
    <p class="fu-intro">目标 F59：内存条是否异常。比较默认参数诊断、跨插槽复测和替换对照三个证据来源，保留证据不足与冲突。</p>
    <div class="fu-actions">
      <button class="btn ghost" @click="preset('agreement')">一致证据示例</button>
      <button class="btn ghost" @click="preset('conflict')">冲突证据示例</button>
      <button class="btn ghost" @click="preset('unknown')">清空证据</button>
      <button class="btn ghost" @click="importObserved">导入工作台标注</button>
      <button class="btn primary" :disabled="busy || !sensors.length" @click="calculate">{{ busy ? '计算中…' : '计算融合' }}</button>
    </div>
    <p class="fu-origin">{{ inputOrigin }}</p>
    <div class="fu-sources">
      <div v-for="sensor in sensors" :key="sensor.source" class="fu-source">
        <h3>{{ sensor.label }} <code>{{ sensor.code }}</code></h3>
        <label>实测条件
          <select v-model="values[sensor.code]" :aria-label="sensor.label + '实测条件'">
            <option value="unknown">未观测</option><option value="yes">成立</option><option value="no">不成立</option>
          </select>
        </label>
        <label>可靠度 r
          <input v-model.number="reliabilities[sensor.source]" type="number" min="0" max="1" step="0.05" :aria-label="sensor.label + '可靠度'" />
        </label>
        <p>成立时支持异常 {{ pct(sensor.positive) }}，不成立时支持正常 {{ pct(sensor.negative) }}，其余分配给未知。</p>
      </div>
    </div>
    <label class="fu-extra">规则补充条件 E133（仅供严格规则判定）
      <select v-model="values.E133" aria-label="规则补充条件E133"><option value="unknown">未观测</option><option value="yes">成立</option><option value="no">不成立</option></select>
    </label>
    <p v-if="error" class="fu-error" role="alert">{{ error }}</p>
    <template v-if="result">
      <div class="fu-verdict" aria-live="polite">
        <div><span>改进方案判断</span><h3>{{ result.robust.decision }}</h3></div>
        <div><span>信任区间 Bel / Pl</span><strong>{{ pct(result.robust.belief) }} ~ {{ pct(result.robust.plausibility) }}</strong></div>
        <div><span>保留未知量</span><strong>{{ pct(result.robust.mass.unknown) }}</strong></div>
      </div>
      <div class="fu-table-wrap">
        <table class="fu-table">
          <thead><tr><th>合成方案</th><th>冲突 K</th><th>Bel(异常)</th><th>Pl(异常)</th><th>未知 m(Θ)</th><th>决策</th></tr></thead>
          <tbody><tr v-for="row in comparisons" :key="row.name"><td>{{ row.name }}</td><td>{{ pct(row.value.conflict) }}</td><td>{{ pct(row.value.belief) }}</td><td>{{ pct(row.value.plausibility) }}</td><td>{{ pct(row.value.mass?.unknown) }}</td><td>{{ row.value.decision }}</td></tr></tbody>
        </table>
      </div>
      <p class="fu-hybrid"><b>融合建议：{{ result.hybrid.recommendation }}</b><br />严格规则 F59：{{ result.hybrid.target_rule_fired ? '已满足全部前提' : '前提尚未齐备' }}。
        Noisy-OR 证据置信度：{{ pct(result.hybrid.bayes_confidence) }}。D-S 独立展示冲突与未知，不把三类输出直接平均。</p>
      <p class="fu-note">已使用 {{ result.source_count }} 个证据源。{{ result.ignored_evidences.length }} 项观测未进入 D-S（只使用 E129 / E131 / E132）。{{ result.disclaimer }}</p>
    </template>
  </div>
</template>

<style scoped>
.fusion { display:flex; flex-direction:column; gap:18px; color:var(--text-2) }
.fu-intro { margin:0; font-size:16px; line-height:1.8; max-width:1040px }
.fu-actions { display:flex; flex-wrap:wrap; gap:10px }
.fu-actions button { font:inherit; font-size:13px; padding:10px 16px; border:1px solid var(--border-strong); border-radius:7px; background:var(--surface-2); color:var(--text-2); cursor:pointer }
.fu-actions button:hover { border-color:var(--accent); color:var(--accent) }
.fu-actions button.primary { background:var(--accent-soft); color:var(--accent); border-color:var(--accent) }
.fu-actions button:disabled { opacity:.5; cursor:wait }
.fu-origin { color:var(--warning); font-size:12px; margin:0 }
.fu-sources { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:18px }
.fu-source { background:var(--surface-2); border:1px solid var(--border); padding:18px; border-radius:10px }
.fu-source h3 { font-size:15px; color:var(--text); margin:0 0 16px; line-height:1.6 }
.fu-source code { color:var(--accent); font-size:12px }
.fu-source label { display:flex; align-items:center; justify-content:space-between; gap:10px; margin:12px 0; font-size:13px }
.fusion select,.fusion input { background:var(--surface-solid); border:1px solid var(--border-strong); color:var(--text); padding:8px; border-radius:5px; max-width:130px }
.fusion :is(button,select,input):focus-visible { outline:2px solid var(--accent); outline-offset:3px }
.fu-source p,.fu-note { font-size:12px; line-height:1.8; color:var(--text-3); margin:0 }
.fu-extra { font-size:13px; display:flex; gap:20px; align-items:center }
.fu-verdict { display:flex; flex-wrap:wrap; gap:50px; padding:20px 0; border-top:1px solid var(--border); border-bottom:1px solid var(--border) }
.fu-verdict span { font-size:12px; color:var(--text-3) }
.fu-verdict h3 { margin:8px 0 0; font-size:26px; color:var(--accent) }
.fu-verdict strong { display:block; margin-top:9px; font-size:24px; color:var(--text) }
.fu-table-wrap { overflow-x:auto }
.fu-table { width:100%; border-collapse:collapse; font-size:14px }
.fu-table th,.fu-table td { text-align:left; padding:14px 12px; border-bottom:1px solid var(--border); white-space:nowrap }
.fu-table th { color:var(--text-3); font-weight:500 }
.fu-table tbody tr:last-child { color:var(--accent); background:var(--accent-soft) }
.fu-hybrid { font-size:14px; line-height:1.9; margin:0 }
.fu-error { color:var(--danger) }
@media(max-width:1100px) { .fu-sources { grid-template-columns:1fr } .fu-verdict {gap:24px} }
</style>
