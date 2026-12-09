<script setup>
/**
 * TriageEntry —— 选方向（只剩「按类别」一条路）
 *
 * 629 个现象不可能平铺成复选框，所以入口分两条路：
 *   ① 按类别  —— 22 个故障场景（唯一入口）
 *   ② 搜现象  —— 已经知道要填什么，直接搜（在下方「② 搜现象」）
 *
 * ## 「按阶段」入口为什么删了
 * 原来的 4 张阶段卡（疑似不上电/自检失败/系统启动失败/显示链路异常）
 * 实测与类别「分诊与诊断边界」高度重叠 —— 10 个阶段检查项里 8 个
 * 只属于那一个类别，选「疑似不上电」和选该类别拿到的第一问基本同一批。
 * 且阶段按「开机步骤」、类别按「子系统」，两套组织法并存反而要用户
 * 先做一道「该按哪种分法找」的选择题。定版删掉阶段入口，保留单一分类法；
 * F1~F4 阶段结论仍由知识库推理产出（入口 ≠ 推理链路）。
 *
 * ## 选定类别后为什么不再列现象清单
 * 一个类别下有 19~36 个现象、10~16 条结论。之前把它们全部平铺成可点按钮，
 * 用户选完方向立刻面对 **52 个可点项**；再点「全部加入待标注」，
 * 左栏就会冒出 36 行、每行 3 个按钮。而用户的目标只是「知道电脑哪里坏了」。
 *
 * 现在选定方向只做一件事：**把第一个该确认的现象交给思考流的问答区**。
 * 现象清单与结论清单仍在，但默认折叠 —— 它们从「待办清单」降级成「参考资料」。
 */
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'

import {
  askGoal,
  category,
  clearDirection,
  direction,
  loadCategory,
  openStream,
  setDirection,
  stage,
  symbolMap,
  triage,
} from '../stores/workspace'
import { buildIndex, search as fuzzySearch } from '../utils/fuzzy'

const busy = ref(false)

const cats = computed(() => triage.value?.categories || [])

/**
 * 类别筛选（只筛 22 个「类别名」，不搜 629 个现象 —— 后者是右侧「② 搜现象」的职责）。
 * 复用前端的模糊内核，让「内存」「散热」这类别名也能命中类别。
 */
const catQuery = ref('')
const catIndex = computed(() =>
  buildIndex(cats.value.map((name) => ({ code: name, label: name })))
)
const visibleCats = computed(() => {
  if (!catQuery.value.trim()) return cats.value
  return fuzzySearch(catIndex.value, catQuery.value, 200).map((x) => x.label)
})

/**
 * 把类别数据整理成「方向」。
 *
 * 三处整理：
 *   · 只保留 **E（现象）前提**。rules 接口给的是完整逻辑前提，里面混着 F（结论）——
 *     例如 R27 的前提里有 `F1 阶段：疑似不上电`，那是链条上游推出来的，
 *     用户没法直接观测，拿去问他不成立。实测「外部供电与电源」方向的第一问
 *     就会变成「F1」，必须挡掉。
 *   · 给每条规则补上 strength —— rules 接口不带这个字段，但它决定问答排序里
 *     「可能的原因」要排在「边界提示」前面，所以从 conclusions 里按 F 编码查回来。
 *   · 过滤掉 is_context 的前提（如 E1「本案例为台式计算机整机诊断」）——
 *     这些是知识库的适用条件，用户没法观测。注意知识库只标了 E1 一条，
 *     其余同类的（如 E170「本案例涉及Windows 10或11环境」）交给 rankFromRules 降权处理。
 */
function buildDirection(c) {
  const meta = {}
  for (const x of c.conclusions || []) meta[x.code] = x

  const rules = []
  for (const r of c.rules || []) {
    const reqs = (r.requires || []).filter((p) => {
      if (!p || !p.symbol) return false
      const s = symbolMap.value[p.symbol]
      return s ? s.kind === 'E' && !s.is_context : false
    })
    if (!reqs.length) continue
    rules.push({ ...r, requires: reqs, strength: meta[r.conclusion]?.strength })
  }

  return {
    kind: 'category',
    name: c.category,
    symptomCount: c.symptom_count,
    conclusionCount: (c.conclusions || []).length,
    ruleCount: rules.length,
    rules,
    codes: (c.symptoms || []).map((s) => s.code),
  }
}

async function pickCategory(name) {
  if (!name) return
  busy.value = true
  try {
    await loadCategory(name)
    if (category.value) {
      setDirection(buildDirection(category.value))
      // 同理：选定类别即进入问答 —— 第一问由 rankFromRules 本地算出，先摆出来。
      openStream()
    }
  } catch (e) {
    exitCategoryDetail()
    clearDirection()
    ElMessage.error(e.message || '类别载入失败')
  } finally {
    busy.value = false
  }
}

/** 收起类别详情卡（切换方向 / 退出方向时都要做） */
function exitCategoryDetail() {
  category.value = null
}

/** 退出方向：清掉上下文，回到「先选一个方向」的状态 */
function exitDirection() {
  clearDirection()
  exitCategoryDetail()
  ElMessage.info('已退出当前方向 —— 可以重新选一个。')
}

function addOne(code) {
  const added = stage(code)
  if (!added) ElMessage.info('这一项已经标注过，或已在待标注里了。')
}

function stageAllSymptoms() {
  if (!category.value) return
  const codes = category.value.symptoms.map((s) => s.code)
  const added = stage(codes)
  if (!added) {
    ElMessage.info('该类别下的现象都已在待标注或已标注里了。')
    return
  }
  ElMessage.success(`已加入 ${added} 项待标注。`)
}

function onAsk(goal) {
  askGoal(goal).catch((e) => ElMessage.error(e.message || '问询失败'))
}
</script>

<template>
  <!-- 只渲染内容，不带卡片外壳 —— 外壳与标题统一由 App.vue 的「诊断工作台」提供 -->
  <div class="triage-body">
    <!-- 类别（唯一方向入口；「按阶段」入口已删，理由见文件头注释）。
         22 个全部铺成 chip —— 下拉框要一个个翻，chip 一眼看全还自带筛选 -->
    <input
      v-model="catQuery"
      class="cat-filter"
      type="text"
      placeholder="筛选 22 个类别：内存 / 散热 / 显示…"
    />
    <div class="cat-chips">
      <button
        v-for="(c, i) in visibleCats"
        :key="c"
        type="button"
        class="cat-chip"
        :class="{ on: category?.category === c }"
        :style="{ '--i': i }"
        :disabled="busy"
        @click="pickCategory(c)"
      >
        <span class="cat-idx">{{ String(i + 1).padStart(2, '0') }}</span>
        <span class="cat-name">{{ c }}</span>
      </button>
      <div v-if="!visibleCats.length" class="cat-none faint">
        类别名里没有「{{ catQuery }}」。要按现象找，请用右侧的搜索框。
      </div>
    </div>

    <!-- 已选定方向 -->
    <div v-if="category" class="cat-detail">
      <div class="cat-detail-head">
        <div class="card-title">
          <span class="dir-flag">当前方向</span>
          {{ category.category }}
        </div>
        <button type="button" class="btn tiny" @click="exitDirection">退出方向</button>
      </div>

      <p class="dir-note">
        这个方向有 <b>{{ direction?.ruleCount ?? category.rules.length }}</b> 条规则、
        <b>{{ category.conclusions.length }}</b> 个可能结论、<b>{{ category.symptom_count }}</b> 个现象。
        思考流里已给出<b>第一个</b>要确认的现象 ——
        回答后会自动往下推，不必在这里逐个挑。
      </p>

      <details class="fold">
        <summary>现象清单（{{ category.symptoms.length }} 项，点一下加入待标注）</summary>
        <div class="sym-list">
          <button
            v-for="s in category.symptoms"
            :key="s.code"
            type="button"
            class="sym-item"
            @click="addOne(s.code)"
          >
            <span class="chip">{{ s.code }}</span>
            <span class="sym-label">{{ s.label }}</span>
            <span v-if="s.is_new" class="tag-new">补充</span>
          </button>
        </div>
        <button type="button" class="link batch" @click="stageAllSymptoms">
          把这 {{ category.symptoms.length }} 项全部加入待标注
        </button>
      </details>

      <details class="fold">
        <summary>可能给出的结论（{{ category.conclusions.length }} 条，点一下问「如何确认」）</summary>
        <div class="sym-list">
          <button
            v-for="c in category.conclusions"
            :key="c.code"
            type="button"
            class="sym-item concl"
            @click="onAsk(c.code)"
          >
            <span class="chip">{{ c.code }}</span>
            <span class="sym-label">{{ c.text }}</span>
            <span class="tag-type">{{ c.rule_type }}</span>
          </button>
        </div>
      </details>
    </div>
  </div>
</template>

<style scoped>
/* 类别筛选框 */
.cat-filter {
  width: 100%;
  font-family: inherit;
  font-size: 13px;
  color: var(--text);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 10px 13px;
  margin-bottom: 12px;
  outline: none;
  transition: border-color 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
}

.cat-filter::placeholder {
  color: var(--text-3);
}

.cat-filter:focus {
  border-color: var(--primary);
  background: var(--surface-solid);
  box-shadow: 0 0 0 3px var(--primary-soft);
}

/* 22 个类别：网格卡片（不是扁 chip）——
   两列排布，每张卡带编号，选中时整块亮起并向外发光。 */
.cat-chips {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(148px, 1fr));
  gap: 7px;
}

.cat-chip {
  appearance: none;
  font-family: inherit;
  display: flex;
  align-items: center;
  gap: 8px;
  text-align: left;
  font-size: 12.5px;
  line-height: 1.4;
  color: var(--text-2);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 9px 11px;
  cursor: pointer;
  position: relative;
  overflow: hidden;
  transition: color 0.16s ease, background 0.16s ease, border-color 0.16s ease,
    transform 0.16s ease, box-shadow 0.16s ease;
  /* 逐个淡入，像面板逐块点亮 */
  animation: fade-up 0.32s cubic-bezier(0.22, 1, 0.36, 1) both;
  animation-delay: calc(var(--i, 0) * 14ms);
}

.cat-idx {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.4px;
  color: var(--text-3);
  background: var(--surface-3);
  border-radius: 4px;
  padding: 1px 4px;
  line-height: 1.5;
  transition: color 0.16s ease, background 0.16s ease;
}

.cat-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cat-chip:hover {
  color: var(--text);
  border-color: var(--primary);
  background: var(--primary-soft);
  transform: translateY(-1px);
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.2);
}

.cat-chip:hover .cat-idx {
  color: var(--accent);
  background: var(--accent-soft);
}

/* 选中态：渐变底 + 青色描边 + 外发光 */
.cat-chip.on {
  color: #fff;
  background: linear-gradient(135deg, var(--primary), #6d5bff);
  border-color: transparent;
  font-weight: 600;
  box-shadow: 0 6px 20px var(--primary-glow);
}

.cat-chip.on .cat-idx {
  color: #fff;
  background: rgba(255, 255, 255, 0.2);
}

.cat-chip:disabled {
  opacity: 0.5;
  cursor: default;
  transform: none;
}

.cat-none {
  grid-column: 1 / -1;
  font-size: 12.5px;
  line-height: 1.7;
  padding: 10px 2px;
}

.cat-detail {
  margin-top: 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 14px;
  background: var(--surface-2);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  box-shadow: var(--shadow-soft);
}

.cat-detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.cat-detail-head .faint {
  font-size: 12px;
  font-weight: 400;
}

/* 方向标识 */
.dir-flag {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.4px;
  color: #fff;
  background: linear-gradient(135deg, var(--primary), #6d5bff);
  border-radius: 5px;
  padding: 2px 7px;
  margin-right: 6px;
  vertical-align: 1px;
  box-shadow: 0 2px 10px var(--primary-glow);
}

.dir-note {
  margin: 0 0 12px;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--text-2);
}

.dir-note b {
  color: var(--accent);
  font-family: var(--font-mono);
  font-weight: 700;
}

/* 折叠的参考资料 —— 默认收起的现象/结论清单 */
.fold {
  margin-top: 10px;
  border-top: 1px solid var(--border);
  padding-top: 10px;
}

.fold summary {
  cursor: pointer;
  font-size: 12.5px;
  color: var(--text-2);
  outline: none;
  transition: color 0.15s ease;
  list-style-position: inside;
}

.fold summary:hover {
  color: var(--accent);
}

.fold .sym-list {
  margin-top: 9px;
}

.fold .link.batch {
  appearance: none;
  border: none;
  background: none;
  font-family: inherit;
  font-size: 11.5px;
  color: var(--text-3);
  cursor: pointer;
  padding: 8px 2px 0;
  transition: color 0.15s ease;
}

.fold .link.batch:hover {
  color: var(--accent);
}

.sym-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  max-height: 300px;
  overflow-y: auto;
  padding-right: 4px;
}

.sym-item {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  text-align: left;
  appearance: none;
  font-family: inherit;
  cursor: pointer;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 6px 9px;
  font-size: 12.5px;
  color: var(--text-2);
  transition: border-color 0.15s ease, color 0.15s ease, transform 0.15s ease;
}

.sym-item:hover {
  border-color: var(--primary);
  color: var(--text);
  transform: translateX(2px);
}

.sym-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tag-new {
  flex: 0 0 auto;
  font-size: 10.5px;
  color: var(--warning);
  background: var(--warning-soft);
  border-radius: 5px;
  padding: 1px 5px;
}

.tag-type {
  flex: 0 0 auto;
  font-size: 10.5px;
  color: var(--text-3);
  font-family: var(--font-mono);
}

.btn.tiny {
  font-size: 12px;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--surface);
  color: var(--text-2);
  cursor: pointer;
  font-family: inherit;
  transition: color 0.15s ease, border-color 0.15s ease;
}

.btn.tiny:hover {
  border-color: var(--danger);
  color: var(--danger);
}
</style>
