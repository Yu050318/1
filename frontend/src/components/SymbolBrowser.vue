<script setup>
/**
 * SymbolBrowser —— 知识库视图里的符号浏览器
 *
 * 知识库有 896 个符号（630 现象 E + 266 结论 F）。光看四个统计数字
 * 没什么用 —— 让人能真的翻、能搜、能看懂每个符号是什么，才叫「知识库」。
 *
 * 复用前端已有的模糊搜索内核（utils/fuzzy.js），与「搜现象」同一套匹配逻辑，
 * 所以乱序、错字、编码直查都能命中。
 */
import { computed, ref } from 'vue'

import { symbols } from '../stores/workspace'
import { buildIndex, search as fuzzySearch } from '../utils/fuzzy'

const query = ref('')
const kindFilter = ref('ALL')

/** E / F 两类符号各自的检索索引（按需构建，缓存） */
let _idxE = null
let _idxF = null
let _srcE = null
let _srcF = null

function indexOf(kind) {
  const pool = symbols.value.filter((s) => s.kind === kind)
  if (kind === 'E') {
    if (_srcE !== pool) {
      _srcE = pool
      _idxE = buildIndex(pool)
    }
    return { idx: _idxE, pool }
  }
  if (_srcF !== pool) {
    _srcF = pool
    _idxF = buildIndex(pool)
  }
  return { idx: _idxF, pool }
}

const counts = computed(() => {
  const list = symbols.value
  return {
    ALL: list.length,
    E: list.filter((s) => s.kind === 'E').length,
    F: list.filter((s) => s.kind === 'F').length,
  }
})

const hits = computed(() => {
  const q = query.value.trim()
  const kind = kindFilter.value

  if (!q) {
    // 没搜索词：按 kind 列出前 60 个
    const pool = symbols.value.filter((s) => (kind === 'ALL' ? true : s.kind === kind))
    return pool.slice(0, 60).map((s) => ({ ...s, _marks: [] }))
  }

  // 有搜索词：E 和 F 一起搜（用户在脑子里不一定分得清现象和结论）。
  // fuzzySearch 内部已按相关度排好序，这里保留各自顺序即可 ——
  // 再按 _score 排是多余的（search 不暴露该字段）。
  const out = []
  if (kind === 'ALL' || kind === 'E') out.push(...fuzzySearch(indexOf('E').idx, q, 50))
  if (kind === 'ALL' || kind === 'F') out.push(...fuzzySearch(indexOf('F').idx, q, 50))
  return out.slice(0, 80)
})

const total = computed(() => counts.value[kindFilter.value])
</script>

<template>
  <div class="sb">
    <div class="sb-head">
      <div class="sb-title">
        <span class="sb-kicker">SYMBOLS</span>
        <span class="sb-name">符号浏览</span>
        <span class="sb-count">{{ total }} 个 · 显示 {{ hits.length }}</span>
      </div>

      <div class="sb-controls">
        <!-- 类型筛选 -->
        <div class="sb-seg">
          <button
            v-for="k in ['ALL', 'E', 'F']"
            :key="k"
            type="button"
            class="sb-seg-btn"
            :class="{ on: kindFilter === k }"
            @click="kindFilter = k"
          >
            {{ k === 'ALL' ? '全部' : k === 'E' ? '现象 E' : '结论 F' }}
            <i>{{ counts[k] }}</i>
          </button>
        </div>

        <!-- 搜索 -->
        <input
          v-model="query"
          class="sb-input"
          type="text"
          placeholder="搜索符号：内存 / E91 / 黑屏…"
        />
      </div>
    </div>

    <div class="sb-list">
      <div v-for="s in hits" :key="s.code" class="sb-item" :class="s.kind">
        <span class="sb-code">{{ s.code }}</span>
        <span class="sb-label">{{ s.label }}</span>
        <span v-if="s.source === 'overlay'" class="sb-tag">补充</span>
        <span v-if="s.is_context" class="sb-tag ctx">上下文</span>
      </div>
      <div v-if="!hits.length" class="sb-empty">
        没有匹配的符号 —— 试试更短的关键词，或直接输编码（如 <code>E91</code>）。
      </div>
    </div>
  </div>
</template>

<style scoped>
.sb {
  margin-top: 14px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  box-shadow: var(--shadow-soft);
  overflow: hidden;
}

.sb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding: 13px 16px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}

.sb-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.sb-kicker {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.6px;
  color: var(--accent);
}

.sb-name {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text);
}

.sb-count {
  font-size: 11px;
  font-family: var(--font-mono);
  color: var(--text-3);
}

.sb-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

/* 类型分段控件 */
.sb-seg {
  display: flex;
  gap: 2px;
  padding: 3px;
  border-radius: 9px;
  background: var(--surface-3);
  border: 1px solid var(--border);
}

.sb-seg-btn {
  appearance: none;
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-3);
  background: transparent;
  border: none;
  border-radius: 6px;
  padding: 4px 10px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  transition: color 0.14s ease, background 0.14s ease;
}

.sb-seg-btn i {
  font-style: normal;
  font-family: var(--font-mono);
  font-size: 9.5px;
  opacity: 0.7;
}

.sb-seg-btn:hover {
  color: var(--text);
}

.sb-seg-btn.on {
  color: #fff;
  background: linear-gradient(135deg, var(--primary), #6d5bff);
  box-shadow: 0 3px 10px var(--primary-glow);
}

.sb-input {
  font-family: inherit;
  font-size: 12.5px;
  color: var(--text);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 8px 13px;
  outline: none;
  min-width: 230px;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.sb-input::placeholder {
  color: var(--text-3);
}

.sb-input:focus {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft);
}

/* ---------- 列表 ---------- */
.sb-list {
  max-height: 400px;
  overflow-y: auto;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.sb-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  font-size: 12.5px;
  color: var(--text-2);
  transition: background 0.13s ease, border-color 0.13s ease;
}

.sb-item:hover {
  background: var(--surface-2);
  border-color: var(--border);
}

.sb-code {
  flex: 0 0 auto;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 5px;
  letter-spacing: 0.2px;
}

/* 现象 E —— 青色；结论 F —— 紫色 */
.sb-item.E .sb-code {
  color: var(--accent);
  background: var(--accent-soft);
}

.sb-item.F .sb-code {
  color: var(--violet);
  background: var(--violet-soft);
}

.sb-label {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sb-tag {
  flex: 0 0 auto;
  font-size: 10px;
  color: var(--warning);
  background: var(--warning-soft);
  border-radius: 4px;
  padding: 0 5px;
}

.sb-tag.ctx {
  color: var(--text-3);
  background: var(--surface-3);
}

.sb-empty {
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--text-3);
  padding: 22px 14px;
  text-align: center;
}

.sb-empty code {
  background: var(--surface-3);
  border-radius: 4px;
  padding: 1px 5px;
  font-family: var(--font-mono);
  font-size: 11.5px;
}
</style>
