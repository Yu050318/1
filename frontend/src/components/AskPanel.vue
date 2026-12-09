<script setup>
/**
 * AskPanel —— 反向问询弹层
 *
 * 给一个目标结论，回答「要确认/排除它，还缺哪些现象」。
 * 这是 629 个现象能用的前提：用户不必知道该填哪个编码，
 * 从「我怀疑是内存问题」出发，让系统反过来告诉他要看什么。
 */
import { computed } from 'vue'
import { ElMessage } from 'element-plus'

import { askLoading, askResult, closeAsk, stage } from '../stores/workspace'

const branches = computed(() => askResult.value?.branches || [])
const questions = computed(() => askResult.value?.questions || [])

/**
 * 待补现象的悬停说明。
 * 注意：反向问询返回的 question **没有 want / unlocks**（是 null），
 * 所以只能在真有值时才写出来 —— 不能默认「需成立」，那是在编造。
 */
function qTitle(q) {
  const parts = [q.label]
  if (q.want === true) parts.push('需实测为「成立」')
  else if (q.want === false) parts.push('需实测为「不成立」')
  const un = (q.unlocks || []).join('、')
  if (un) parts.push(`补它可推进：${un}`)
  return parts.join(' · ')
}

function wantText(w) {
  return w ? '成立' : '不成立'
}

function addAll() {
  if (!questions.value.length) {
    ElMessage.info('没有待补采的现象。')
    return
  }
  const added = stage(questions.value.map((q) => q.symbol))
  if (!added) {
    ElMessage.info('这些现象都已标注过，或已在待标注里了。')
  } else {
    ElMessage.success(`已把 ${added} 项待验证现象加入待标注。`)
  }
  closeAsk()
}

function add(codes) {
  const added = stage(codes)
  if (!added) {
    ElMessage.info('这一项已经标注过，或已在待标注里了。')
  } else {
    ElMessage.success('已加入待标注。')
  }
}
</script>

<template>
  <div class="mask" @click.self="closeAsk">
    <div class="dialog">
      <div class="dlg-head">
        <div class="dlg-title">
          如何确认
          <span class="dlg-goal">{{ askResult?.goal_text }}</span>
          <span class="chip">{{ askResult?.goal }}</span>
          <span v-if="askResult?.already_satisfied" class="ok-tag">当前证据已满足</span>
        </div>
        <button type="button" class="close" @click="closeAsk">×</button>
      </div>

      <div v-if="askLoading" class="loading">查询中…</div>

      <template v-else-if="askResult">
        <div class="note faint">{{ askResult.note }}</div>

        <div class="sec">
          <div class="sec-title">验证分支（{{ branches.length }}）</div>
          <div v-for="b in branches" :key="b.rule_id" class="branch" :class="{ sat: b.satisfied }">
            <div class="branch-head">
              <span class="mono">{{ b.rule_id }}</span>
              <span class="chip">{{ b.rule_type }}</span>
              <span v-if="b.source === 'overlay'" class="tag-overlay">补充分支</span>
              <span v-if="b.satisfied" class="ok-tag">已满足</span>
            </div>
            <div class="mono expr">{{ b.logic_expression }}</div>
            <div v-if="b.verification_steps" class="step faint">验证：{{ b.verification_steps }}</div>

            <div v-if="b.unknown.length" class="kv">
              <span class="k">待验证</span>
              <span class="v">
                <button
                  v-for="u in b.unknown"
                  :key="u.symbol"
                  type="button"
                  class="pill info"
                  @click="add([u.symbol])"
                >
                  {{ u.symbol }} {{ u.label }}
                  <i class="want">{{ wantText(u.want) }}</i>
                  <i v-if="u.is_new" class="new">补充</i>
                </button>
              </span>
            </div>
            <div v-if="b.available.length" class="kv">
              <span class="k">已具备</span>
              <span class="v">
                <span v-for="a in b.available" :key="a.symbol" class="pill ok">
                  {{ a.symbol }} {{ a.label }}
                </span>
              </span>
            </div>
            <div v-if="b.blocked.length" class="kv">
              <span class="k">已被否决</span>
              <span class="v">
                <span v-for="a in b.blocked" :key="a.symbol" class="pill bad">
                  {{ a.symbol }} {{ a.label }}
                </span>
              </span>
            </div>
          </div>
        </div>

        <div v-if="questions.length" class="sec">
          <div class="sec-title">按收益排序的待补现象（出现在多个分支里，补它最划算）</div>
          <div class="q-row">
            <button
              v-for="q in questions"
              :key="q.symbol"
              type="button"
              class="q-chip"
              :title="qTitle(q)"
              @click="add([q.symbol])"
            >
              <span class="chip">{{ q.symbol }}</span>
              <span class="q-label">{{ q.label }}</span>
              <span class="q-bears" title="补测它的收益：它出现在几个分支里，越大越优先">↗ {{ q.bears_on }}</span>
              <span v-if="q.is_new" class="tag-new">补充</span>
            </button>
          </div>
        </div>
      </template>

      <div class="dlg-foot">
        <button type="button" class="btn ghost" @click="closeAsk">关闭</button>
        <button type="button" class="btn primary" @click="addAll">全部加入待标注</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mask {
  position: fixed;
  inset: 0;
  background: rgba(4, 7, 14, 0.62);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  z-index: 2000;
}

.dialog {
  width: min(760px, 100%);
  max-height: 86vh;
  overflow-y: auto;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow), 0 0 60px -20px var(--primary-glow);
  backdrop-filter: blur(var(--glass-blur));
  -webkit-backdrop-filter: blur(var(--glass-blur));
  padding: 20px 22px;
  position: relative;
  animation: dlg-in 0.32s cubic-bezier(0.22, 1, 0.36, 1) both;
}

/* 弹窗顶部一道渐变高光，和 .card 同一套玻璃语言 */
.dialog::before {
  content: '';
  position: absolute;
  left: 24px;
  right: 24px;
  top: -1px;
  height: 1px;
  background: linear-gradient(
    90deg,
    transparent,
    rgba(122, 190, 255, 0.5),
    rgba(167, 139, 250, 0.4),
    transparent
  );
}

@keyframes dlg-in {
  from {
    opacity: 0;
    transform: translateY(14px) scale(0.98);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

.dlg-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 6px;
}

.dlg-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.3px;
  flex-wrap: wrap;
}

.dlg-goal {
  font-size: 13px;
  color: var(--text-2);
  font-weight: 400;
}

.close {
  appearance: none;
  border: 1px solid var(--border);
  background: var(--surface-2);
  border-radius: 8px;
  font-size: 18px;
  line-height: 1;
  color: var(--text-3);
  cursor: pointer;
  padding: 3px 9px;
  flex: 0 0 auto;
  transition: color 0.15s ease, border-color 0.15s ease;
}

.close:hover {
  color: var(--danger);
  border-color: var(--danger);
}

.loading {
  padding: 24px 0;
  text-align: center;
  color: var(--text-3);
  font-size: 13px;
  font-family: var(--font-mono);
}

.note {
  font-size: 11.5px;
  margin-bottom: 12px;
  line-height: 1.6;
}

.sec + .sec {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}

.sec-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-2);
  margin-bottom: 9px;
  letter-spacing: 0.3px;
}

.branch {
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 11px 13px;
  background: var(--surface-2);
  transition: border-color 0.15s ease;
}

.branch + .branch {
  margin-top: 8px;
}

.branch.sat {
  border-color: var(--success);
  background: var(--success-soft);
  box-shadow: 0 0 18px -8px var(--success);
}

.branch-head {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  color: var(--text-2);
}

.expr {
  font-size: 11.5px;
  color: var(--text);
  margin-top: 5px;
  word-break: break-all;
  font-family: var(--font-mono);
}

.step {
  font-size: 11.5px;
  margin-top: 4px;
  line-height: 1.6;
}

.kv {
  display: flex;
  gap: 8px;
  margin-top: 7px;
  font-size: 11.5px;
}

.k {
  flex: 0 0 auto;
  color: var(--text-3);
  padding-top: 2px;
}

.v {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border-radius: 999px;
  padding: 2px 9px;
  border: 1px solid transparent;
  font-size: 11.5px;
}

.pill.info {
  appearance: none;
  font-family: inherit;
  cursor: pointer;
  background: var(--surface);
  border-color: var(--border-strong);
  color: var(--text-2);
  transition: border-color 0.15s ease, color 0.15s ease;
}

.pill.info:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.pill.ok {
  background: var(--success-soft);
  color: var(--success);
}

.pill.bad {
  background: var(--danger-soft);
  color: var(--danger);
}

.pill .want,
.pill .new {
  font-style: normal;
  font-size: 10px;
  opacity: 0.85;
}

.q-row {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.q-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  appearance: none;
  font-family: inherit;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 5px 11px 5px 6px;
  font-size: 12px;
  color: var(--text-2);
  cursor: pointer;
  max-width: 100%;
  transition: border-color 0.15s ease, color 0.15s ease, transform 0.15s ease;
}

.q-chip:hover {
  border-color: var(--accent);
  color: var(--text);
  transform: translateY(-1px);
}

.q-label {
  max-width: 250px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.q-bears {
  font-size: 11px;
  color: var(--accent);
  font-family: var(--font-mono);
}

.tag-new,
.tag-overlay {
  font-size: 10px;
  color: var(--warning);
  background: var(--warning-soft);
  border-radius: 4px;
  padding: 0 5px;
}

.ok-tag {
  font-size: 10.5px;
  font-weight: 700;
  color: var(--success);
  background: var(--success-soft);
  border-radius: 4px;
  padding: 0 5px;
}

.dlg-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}

.btn {
  appearance: none;
  font-family: inherit;
  font-size: 13px;
  border-radius: 999px;
  padding: 8px 20px;
  cursor: pointer;
  border: 1px solid transparent;
  transition: color 0.15s ease, background 0.15s ease, border-color 0.15s ease,
    box-shadow 0.15s ease, transform 0.15s ease;
}

.btn.ghost {
  background: transparent;
  border-color: var(--border-strong);
  color: var(--text-2);
}

.btn.ghost:hover {
  color: var(--text);
  background: var(--surface-2);
}

.btn.primary {
  color: #fff;
  background: linear-gradient(135deg, var(--primary), #6d5bff);
  box-shadow: 0 4px 16px var(--primary-glow);
}

.btn.primary:hover {
  transform: translateY(-1px);
  box-shadow: 0 8px 26px var(--primary-glow);
}
</style>
