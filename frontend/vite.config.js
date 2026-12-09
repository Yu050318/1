import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 后端地址：默认本地 8000。
// 生产部署时把 /api 交给 nginx 反代，无需改这里。
const BACKEND = process.env.VITE_BACKEND || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [vue()],
  server: {
    // 5180：5173 上通常跑着用户的其它项目（如民航售票系统），避开它
    port: 5180,
    // 前端统一请求 /api/**，由 dev server 代理到后端，避免浏览器跨域。
    // 后端本身也已挂 CORSMiddleware，两条路都留着，双保险。
    proxy: {
      '/api': {
        target: BACKEND,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 1200,
  },
})
