import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const backendPort = process.env.BACKEND_PORT || '8000'
// 默认只监听本机，避免同一局域网的人通过开发服务器访问后端。
// 需要手机/局域网调试时显式设置 VITE_DEV_HOST=0.0.0.0。
const devHost = process.env.VITE_DEV_HOST || '127.0.0.1'

// 前端 :5173，把 /api 代理到后端 :8000，避免跨域、贴近上云后的同源部署
export default defineConfig({
  plugins: [react()],
  server: {
    host: devHost,
    port: 5173,
    proxy: {
      '/api': `http://localhost:${backendPort}`,
    },
  },
})
