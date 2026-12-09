/**
 * API 封装（v2.0）
 *
 * 统一出口是 /api/**，开发环境由 vite 代理到 http://127.0.0.1:8000，
 * 生产环境由 nginx 反代。如需直连可在 .env 里设 VITE_API_BASE。
 */
import axios from 'axios'

const http = axios.create({
  baseURL: import.meta.env.VITE_API_BASE || '/api',
  timeout: 20000,
  headers: { 'Content-Type': 'application/json' },
})

/** 把 axios 的错误统一翻译成人话，方便直接丢进提示条 */
function toFriendlyError(err) {
  if (err.response) {
    const d = err.response.data
    // FastAPI 的 422 校验失败结构是 { detail: [...] }
    if (d?.detail && Array.isArray(d.detail)) {
      return new Error('请求体不合法：' + d.detail.map((x) => x.msg).join('；'))
    }
    const msg = d?.message || d?.detail || `请求失败（HTTP ${err.response.status}）`
    return new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  if (err.code === 'ECONNABORTED') return new Error('请求超时，请检查后端是否在运行。')
  return new Error('无法连接后端服务，请确认已在 8000 端口启动。')
}

async function get(path, params) {
  try {
    const { data } = await http.get(path, { params })
    return data
  } catch (err) {
    throw toFriendlyError(err)
  }
}

async function post(path, body) {
  try {
    const { data } = await http.post(path, body)
    return data
  } catch (err) {
    throw toFriendlyError(err)
  }
}

export const getHealth = () => get('/health')
export const getMeta = () => get('/knowledge/meta')
export const getSymbols = (kind) => get('/knowledge/symbols', kind ? { kind } : undefined)
export const getTriage = () => get('/knowledge/triage')
export const getCategory = (name) => get('/knowledge/category/' + encodeURIComponent(name))
export const searchSymbols = (q, kind = 'E') => get('/search', { q, kind })

/** 三值正向链式推理 */
export const runInfer = (evidences) => post('/chat/rule', { evidences })

/** 贝叶斯概率推理（Noisy-OR 网络）—— 各结论的置信度，互不排斥、不归一化为 1 */
export const runBayes = (evidences) => post('/chat/bayes', { evidences })

export const getDSModel = () => get('/knowledge/ds')
export const runDS = (evidences, reliabilities = {}) => post('/chat/ds', { evidences, reliabilities })

/** 反向问询：给目标结论，问还缺哪些现象 */
export const runAsk = (goal, evidences = {}) => post('/chat/ask', { goal, evidences })

export const getFewshotModels = () => get('/fewshot/models')

export async function predictFewshot(formData) {
  try {
    const { data } = await http.post('/fewshot/predict', formData, {
      timeout: 120000,
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  } catch (err) {
    throw toFriendlyError(err)
  }
}
