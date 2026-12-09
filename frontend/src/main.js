import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
// Element Plus 暗色变量（挂在 html.dark 上生效）
import 'element-plus/theme-chalk/dark/css-vars.css'

import './styles/theme.css'
import App from './App.vue'

/**
 * 主题只有一个来源：App.vue 的 theme ref（默认深色，用户切过则记 localStorage）。
 * 这里不跟着系统变 —— 否则用户明确切到浅色后，系统一变又把他拽回去。
 * index.html 已用同一个 localStorage 键提前定好 class，首屏不会闪。
 */

// 必须显式指定中文语言包：不配的话 Element Plus 所有内置文案都是英文
// （「No matching data」「No data」这类），对中文用户是纯噪音。
createApp(App).use(ElementPlus, { locale: zhCn }).mount('#app')
