import { fileURLToPath, URL } from "node:url"

import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // 开发服务器固定端口 5173
    port: 5173,
    // 后端 FastAPI 运行在 8000，前端通过代理访问 /api 避免跨域
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
      // 实时预览 WebSocket 推流（/ws/preview/{case_id}）
      "/ws": {
        target: "http://127.0.0.1:8000",
        ws: true,
        changeOrigin: true,
      },
    },
  },
  resolve: {
    alias: {
      // 路径别名 @ -> ./src，与 tsconfig.json paths 保持一致
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
})
