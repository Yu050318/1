/**
 * 思考流「就地标注」回归自检
 *
 * 验证的是**组件对 store 的用法契约**（不依赖浏览器）：
 *   1. 点 ✓ / ✗ → setState 写入 observed，且把该项从待标注里摘掉
 *   2. 再点同一个值 → 取消标注，并把它放回待标注（否则用户找不到它去哪了）
 *   3. 点编码主体 → 只进待标注，不产生观测（三值语义：没标注 ≠ 不成立）
 *   4. 底部「重新推理」的项数 diff 算法（改了但还没重推的有几项）
 *
 * 跑法（store 用了无扩展名导入，node 直接跑不了，得先过一遍 esbuild）：
 *   ./node_modules/.bin/esbuild scripts/check-mark.mjs \
 *     --bundle --format=cjs --platform=node \
 *     --external:axios --external:vue --define:import.meta.env='{}' \
 *     --outfile=tmp_check_mark.cjs
 *   node tmp_check_mark.cjs && rm tmp_check_mark.cjs
 */
import {
  clearAll,
  evidences,
  observed,
  setState,
  stage,
  staged,
} from '../src/stores/workspace.js'

let pass = 0
let fail = 0

function check(name, cond, extra = '') {
  if (cond) {
    pass += 1
    console.log(`  ✓ ${name}`)
  } else {
    fail += 1
    console.log(`  ✗ ${name}${extra ? `   → ${extra}` : ''}`)
  }
}

/* 复刻 ThoughtStream.vue 里的 mark() —— 它就是这么调 store 的 */
function mark(symbol, value) {
  if (observed[symbol] === value) {
    setState(symbol, null)
    stage([symbol])
    return 'cancel'
  }
  setState(symbol, value)
  return 'set'
}

/* 复刻 pendingCount 的 diff 算法 */
function pending(prevObj, curObj, hasResult) {
  if (!hasResult) return 0
  const keys = new Set([...Object.keys(prevObj), ...Object.keys(curObj)])
  let n = 0
  for (const k of keys) if (prevObj[k] !== curObj[k]) n += 1
  return n
}

console.log('\n① 就地标注（点 ✓）')
clearAll()
mark('E13', true)
check('observed 写入 E13=true', observed.E13 === true)
check('evidences() 带上 E13', evidences().E13 === true)
check('观测计数为 1', Object.keys(observed).length === 1)

console.log('\n② 再点同一个值 → 取消并放回待标注')
check('返回 cancel', mark('E13', true) === 'cancel')
check('observed 里已无 E13', !('E13' in observed))
check('已放回待标注区', staged.value.includes('E13'))
check('evidences() 为空', Object.keys(evidences()).length === 0)

console.log('\n③ 改判（点另一个值）')
mark('E13', false)
check('E13 变成 false', observed.E13 === false)
check('不在待标注里了', !staged.value.includes('E13'))

console.log('\n④ 点编码主体 → 只进待标注，不产生观测')
clearAll()
check('stage 返回新增 1 项', stage(['E13']) === 1)
check('stage 幂等（重复调用返回 0）', stage(['E13']) === 0)
check('仍没有任何观测（三值语义守住）', !('E13' in observed))
check('在待标注队列里', staged.value.includes('E13'))

console.log('\n⑤ 已标注项不再出现在待标注队列')
clearAll()
stage(['E13'])
mark('E13', true)
check('标注后从待标注摘除', !staged.value.includes('E13'))

console.log('\n⑥ 「重新推理」项数 diff')
check('无改动 → 0', pending({ E1: true }, { E1: true }, true) === 0)
check('新增一项 → 1', pending({ E1: true }, { E1: true, E2: false }, true) === 1)
check('改判一项 → 1', pending({ E1: true }, { E1: false }, true) === 1)
check('取消一项 → 1', pending({ E1: true }, {}, true) === 1)
check('新增+改判 → 2', pending({ E1: true }, { E1: false, E2: true }, true) === 2)
check('还没推理过 → 0', pending({ E1: true }, {}, false) === 0)

console.log(`\n${fail === 0 ? '全部通过' : '有失败'}：${pass} 通过 / ${fail} 失败\n`)
process.exit(fail === 0 ? 0 : 1)
