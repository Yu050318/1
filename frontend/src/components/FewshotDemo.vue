<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { getFewshotModels, predictFewshot } from '../api/diagnose'

const classNames = ref(['类别 A', '类别 B', '类别 C', '类别 D', '类别 E'])
const support = ref([])
const queries = ref([])
const method = ref('calibrated')
const models = ref({ baseline: false, calibrated: false })
const loading = ref(false)
const error = ref('')
const result = ref(null)
const shots = computed(() => support.value.length / 5)
const validCounts = computed(() => support.value.length === 5 || support.value.length === 25)
const validClassNames = computed(() => classNames.value.every((name) => name.trim()) && new Set(classNames.value.map((name) => name.trim())).size === 5)
const validSupportAssignment = computed(() => {
  const counts = classNames.value.map((_, group) => support.value.filter((item) => item.group === group).length)
  return counts.every((count) => count === shots.value)
})
const ready = computed(() => validCounts.value && validClassNames.value && validSupportAssignment.value && queries.value.length > 0 && models.value[method.value])

onMounted(async () => {
  try {
    models.value = (await getFewshotModels()).models || models.value
  } catch (err) {
    error.value = err.message
  }
})

function addFiles(event, target) {
  const incoming = [...(event.target.files || [])]
  const existing = target.value.map((item) => item.file.name + item.file.size)
  const added = incoming.filter((file) => !existing.includes(file.name + file.size)).map((file) => ({ file, preview: URL.createObjectURL(file), group: 0 }))
  target.value = [...target.value, ...added]
  event.target.value = ''
  result.value = null
}

function removeFile(target, index) {
  URL.revokeObjectURL(target.value[index].preview)
  target.value = target.value.filter((_, i) => i !== index)
  result.value = null
}

function onSupportChange(event) {
  if (support.value.length + event.target.files.length > 25) {
    error.value = '支持集最多上传 25 张图片（每类 1 或 5 张）。'
    event.target.value = ''
    return
  }
  error.value = ''
  addFiles(event, support)
}

function onQueryChange(event) {
  if (queries.value.length + event.target.files.length > 30) {
    error.value = '查询集最多上传 30 张图片。'
    event.target.value = ''
    return
  }
  error.value = ''
  addFiles(event, queries)
}

async function classify() {
  if (!ready.value) return
  loading.value = true
  error.value = ''
  result.value = null
  try {
    const body = new FormData()
    support.value.forEach((item) => body.append('support_files', item.file))
    body.append('support_labels', JSON.stringify(support.value.map((item) => classNames.value[item.group])))
    queries.value.forEach((item) => body.append('query_files', item.file))
    body.append('method', method.value)
    result.value = await predictFewshot(body)
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}

onUnmounted(() => [...support.value, ...queries.value].forEach((item) => URL.revokeObjectURL(item.preview)))
</script>

<template>
  <div class="fewshot-shell">
    <header class="fs-intro">
      <div>
        <span class="fs-kicker">EPISODIC CLASSIFICATION / MINI-IMAGENET</span>
        <h2>少样本图像实验</h2>
        <p>给五个新类别各提供 1 或 5 张支持图片，再提交待分类图片。校准模式会用整组无标签查询图片估计分布并更新原型。</p>
      </div>
      <div class="fs-seal"><span>5</span><small>WAY</small></div>
    </header>

    <div class="fs-protocol">
      <div><b>01</b><span>标记支持集</span><small>5 类 × 1 / 5 张</small></div><i>→</i>
      <div><b>02</b><span>提取特征</span><small>ResNet12 · ONNX</small></div><i>→</i>
      <div><b>03</b><span>原型分类</span><small>CPU 推理</small></div>
    </div>

    <div class="fs-controls">
      <label class="fs-select-label" for="fewshot-method">推理模型</label>
      <select id="fewshot-method" v-model="method">
        <option value="calibrated">特征校准 + 自适应原型</option><option value="baseline">ResNet12 基线</option>
      </select>
      <span class="fs-protocol-note" :class="{ transductive: method === 'calibrated' }">{{ method === 'calibrated' ? 'Transductive · 使用无标签查询集' : 'Inductive · 不适配查询集' }}</span>
    </div>

    <div class="fs-columns">
      <section class="fs-column">
        <div class="fs-section-head"><div><span class="fs-step">A</span><h3>支持集</h3></div><span>{{ support.length }} / 25</span></div>
        <p class="fs-help">选取已知类别图片，逐张分配到五个类别之一。</p>
        <div class="fs-class-list">
          <label v-for="(_, index) in classNames" :key="index" class="fs-class-name"><span>{{ String.fromCharCode(65 + index) }}</span><input v-model="classNames[index]" :aria-label="`类别 ${String.fromCharCode(65 + index)} 名称`" maxlength="30" /></label>
        </div>
        <label class="fs-upload"><input type="file" accept="image/jpeg,image/png,image/webp" multiple @change="onSupportChange" /><span class="fs-upload-icon">＋</span><b>添加支持图片</b><small>每张不超过 5 MiB · JPEG / PNG / WebP</small></label>
        <div v-if="support.length" class="fs-file-list">
          <article v-for="(item, index) in support" :key="item.preview" class="fs-file">
            <img :src="item.preview" :alt="item.file.name" /><span class="fs-filename" :title="item.file.name">{{ item.file.name }}</span>
            <select v-model.number="item.group" :aria-label="`为 ${item.file.name} 选择类别`"><option v-for="(_, group) in classNames" :key="group" :value="group">{{ classNames[group] || `类别 ${group + 1}` }}</option></select>
            <button type="button" :aria-label="`移除 ${item.file.name}`" @click="removeFile(support, index)">×</button>
          </article>
        </div>
        <p class="fs-count-hint" :class="{ valid: validCounts && validClassNames && validSupportAssignment }">{{ !validClassNames ? '五个类别名称不可为空或重复' : !validCounts ? '请为每类添加 1 张或 5 张，五类数量必须相等' : !validSupportAssignment ? '请按类别名称为支持图片分组' : `${shots} 张 / 类` }}</p>
      </section>

      <section class="fs-column">
        <div class="fs-section-head"><div><span class="fs-step">B</span><h3>查询集</h3></div><span>{{ queries.length }} / 30</span></div>
        <p class="fs-help">查询图片不需要提供真实类别；校准会在整组图片上估计均值和方差。</p>
        <label class="fs-upload fs-query-upload"><input type="file" accept="image/jpeg,image/png,image/webp" multiple @change="onQueryChange" /><span class="fs-upload-icon">↥</span><b>添加待分类图片</b><small>最多 30 张 · 每张不超过 5 MiB</small></label>
        <div v-if="queries.length" class="fs-query-grid"><figure v-for="(item, index) in queries" :key="item.preview" class="fs-query-image"><img :src="item.preview" :alt="item.file.name" /><figcaption :title="item.file.name">{{ item.file.name }}</figcaption><button type="button" :aria-label="`移除 ${item.file.name}`" @click="removeFile(queries, index)">×</button></figure></div>
        <div v-else class="fs-empty"><span>▧</span><p>待分类图片将在这里预览</p></div>
      </section>
    </div>

    <div v-if="!models[method]" class="fs-unavailable"><b>模型尚未导出</b><span>请先准备数据、训练模型并运行 ONNX 导出脚本；操作命令见仓库实验说明。</span></div>
    <p v-if="error" class="fs-error" role="alert">{{ error }}</p>
    <div class="fs-submit-row"><span>支持集和查询集图片仅发送至本机后端进行推理。</span><button type="button" class="fs-submit" :disabled="!ready || loading" @click="classify">{{ loading ? '正在提取特征…' : '运行分类 →' }}</button></div>

    <section v-if="result" class="fs-results" aria-live="polite">
      <div class="fs-results-head"><div><span class="fs-kicker">PREDICTION RESULTS</span><h3>分类结果</h3></div><span>{{ result.method === 'calibrated' ? `${result.adapted_query_count} 张高置信图片参与原型更新` : 'Baseline 不更新原型' }}</span></div>
      <p v-if="result.calibration_warning" class="fs-count-hint">{{ result.calibration_warning }}</p>
      <article v-for="item in result.predictions" :key="item.filename" class="fs-result-row"><span class="fs-result-name" :title="item.filename">{{ item.filename }}</span><b>{{ item.predicted_class }}</b><div class="fs-confidence"><i :style="{ width: `${item.confidence * 100}%` }" /></div><span class="fs-score">{{ (item.confidence * 100).toFixed(1) }}%</span></article>
    </section>
    <footer class="fs-footnote">研究演示用途。mini-ImageNet 指标应以完整测试 episode 的实际结果为准；端侧延迟请在目标设备单独测量。</footer>
  </div>
</template>

<style scoped>
.fewshot-shell{max-width:1250px;margin:0 auto;padding:8px 4px 36px;color:var(--text)}.fs-intro{display:flex;align-items:center;justify-content:space-between;gap:24px;padding:22px 26px;border:1px solid var(--border);border-radius:18px;background:linear-gradient(120deg,var(--surface),var(--surface-2));box-shadow:0 14px 45px rgba(0,0,0,.12)}.fs-kicker{color:var(--accent);font:600 10px/1.4 var(--font-mono);letter-spacing:1.3px}.fs-intro h2{margin:8px 0 6px;font-size:25px}.fs-intro p{max-width:760px;margin:0;color:var(--text-2);font-size:13px;line-height:1.7}.fs-seal{width:68px;height:68px;flex:0 0 68px;display:flex;flex-direction:column;align-items:center;justify-content:center;border:1px solid var(--accent);border-radius:50%;color:var(--accent);box-shadow:0 0 26px var(--primary-glow),inset 0 0 18px var(--primary-glow)}.fs-seal span{font:700 28px/1 var(--font-mono)}.fs-seal small{margin-top:3px;font:600 9px var(--font-mono);letter-spacing:1.5px}
.fs-protocol{display:flex;align-items:center;gap:16px;margin:16px 0;padding:12px 22px;border:1px solid var(--border);border-radius:13px;background:var(--surface)}.fs-protocol>div{display:grid;grid-template-columns:28px auto;column-gap:8px;flex:1}.fs-protocol b{grid-row:span 2;align-self:center;color:var(--accent);font:600 13px var(--font-mono)}.fs-protocol span{font-size:12px;font-weight:650}.fs-protocol small{color:var(--text-3);font-size:10px}.fs-protocol>i{color:var(--text-3);font-style:normal}.fs-controls{display:flex;align-items:center;gap:12px;margin-bottom:14px}.fs-select-label{color:var(--text-2);font-size:12px}.fs-controls select,.fs-file select{border:1px solid var(--border);border-radius:8px;padding:8px 10px;color:var(--text);background:var(--surface-2);font:inherit}.fs-protocol-note{margin-left:auto;color:var(--text-3);font:10px var(--font-mono)}.fs-protocol-note.transductive{color:var(--warning)}
.fs-columns{display:grid;grid-template-columns:1fr 1fr;gap:14px}.fs-column{min-width:0;padding:17px;border:1px solid var(--border);border-radius:14px;background:var(--surface)}.fs-section-head,.fs-section-head>div{display:flex;align-items:center}.fs-section-head{justify-content:space-between}.fs-section-head h3{margin:0;font-size:15px}.fs-section-head>span{color:var(--text-3);font:11px var(--font-mono)}.fs-step{display:grid;place-items:center;width:25px;height:25px;margin-right:9px;border-radius:7px;background:var(--primary-glow);color:var(--accent);font:600 12px var(--font-mono)}.fs-help{min-height:35px;margin:8px 0 12px;color:var(--text-3);font-size:11px;line-height:1.6}.fs-class-list{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;margin-bottom:12px}.fs-class-name{min-width:0;display:flex;align-items:center;gap:4px;padding:5px;border:1px solid var(--border);border-radius:8px;background:var(--surface-2)}.fs-class-name span{color:var(--accent);font:600 10px var(--font-mono)}.fs-class-name input{min-width:0;width:100%;border:0;outline:0;color:var(--text);background:transparent;font-size:10px}
.fs-upload{min-height:83px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;border:1px dashed var(--border);border-radius:10px;color:var(--text-2);cursor:pointer;transition:border-color .16s,background .16s}.fs-upload:hover{border-color:var(--accent);background:var(--primary-glow)}.fs-upload input{display:none}.fs-upload-icon{color:var(--accent);font:22px var(--font-mono)}.fs-upload b{font-size:11px}.fs-upload small{color:var(--text-3);font-size:9px}.fs-file-list{display:grid;gap:5px;max-height:265px;overflow:auto;margin-top:10px}.fs-file{display:grid;grid-template-columns:32px minmax(50px,1fr) minmax(75px,110px) 24px;align-items:center;gap:8px;min-width:0;padding:5px 7px;border:1px solid var(--border);border-radius:8px;background:var(--surface-2)}.fs-file img{width:32px;height:32px;border-radius:5px;object-fit:cover}.fs-filename,.fs-query-image figcaption{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text-2);font-size:10px}.fs-file select{padding:5px;font-size:10px}.fs-file button,.fs-query-image button{width:23px;height:23px;border:0;border-radius:6px;color:var(--text-3);background:transparent;cursor:pointer;font-size:17px}.fs-file button:hover,.fs-query-image button:hover{color:var(--danger);background:var(--surface)}.fs-count-hint{margin:9px 0 0;color:var(--warning);font-size:10px}.fs-count-hint.valid{color:var(--success)}
.fs-query-upload{min-height:121px}.fs-query-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin-top:10px;max-height:290px;overflow:auto}.fs-query-image{position:relative;min-width:0;margin:0;padding:5px;border:1px solid var(--border);border-radius:8px;background:var(--surface-2)}.fs-query-image img{display:block;width:100%;aspect-ratio:1;border-radius:5px;object-fit:cover}.fs-query-image figcaption{padding:5px 2px 1px}.fs-query-image button{position:absolute;top:7px;right:7px;color:#fff;background:rgba(10,15,22,.72)}.fs-empty{min-height:127px;display:grid;place-content:center;justify-items:center;color:var(--text-3)}.fs-empty span{font-size:26px}.fs-empty p{margin:5px 0;font-size:10px}.fs-unavailable,.fs-error{display:flex;gap:10px;align-items:center;margin-top:13px;padding:10px 12px;border:1px solid var(--warning);border-radius:9px;color:var(--text-2);background:var(--surface-2);font-size:11px}.fs-unavailable b{color:var(--warning);white-space:nowrap}.fs-error{border-color:var(--danger);color:var(--danger)}
.fs-submit-row{display:flex;align-items:center;justify-content:space-between;gap:15px;margin-top:14px}.fs-submit-row>span{color:var(--text-3);font-size:10px}.fs-submit{padding:11px 18px;border:1px solid var(--accent);border-radius:9px;color:#07121a;background:var(--accent);font-size:12px;font-weight:700;cursor:pointer;transition:transform .16s,filter .16s}.fs-submit:hover:not(:disabled){transform:translateY(-1px);filter:brightness(1.08)}.fs-submit:disabled{opacity:.42;cursor:not-allowed}.fs-results{margin-top:20px;padding:18px;border:1px solid var(--border);border-radius:14px;background:var(--surface)}.fs-results-head{display:flex;justify-content:space-between;align-items:end;gap:12px;margin-bottom:12px}.fs-results-head h3{margin:4px 0 0;font-size:16px}.fs-results-head>span{color:var(--text-3);font-size:10px}.fs-result-row{display:grid;grid-template-columns:minmax(100px,1.2fr) minmax(60px,.5fr) minmax(100px,1fr) 55px;gap:12px;align-items:center;padding:9px 0;border-top:1px solid var(--border)}.fs-result-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text-2);font-size:11px}.fs-result-row>b{color:var(--accent);font-size:12px}.fs-confidence{height:5px;overflow:hidden;border-radius:99px;background:var(--surface-2)}.fs-confidence i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--primary),var(--accent))}.fs-score{text-align:right;font:11px var(--font-mono)}.fs-footnote{margin-top:15px;color:var(--text-3);font-size:10px;line-height:1.6}
@media(max-width:850px){.fs-columns{grid-template-columns:1fr}.fs-protocol{gap:8px;padding:12px}.fs-protocol>div{grid-template-columns:23px auto}.fs-intro{padding:17px}}@media(max-width:560px){.fs-intro p{font-size:11px}.fs-seal{width:52px;height:52px;flex-basis:52px}.fs-seal span{font-size:23px}.fs-class-list{grid-template-columns:repeat(3,1fr)}.fs-query-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.fs-result-row{grid-template-columns:minmax(80px,1fr) auto 45px}.fs-confidence{display:none}.fs-protocol small{font-size:8px}.fs-controls{flex-wrap:wrap}.fs-protocol-note{width:100%;margin:0}}
</style>
