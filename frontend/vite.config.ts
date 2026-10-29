import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

const BACKEND = process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:18001'

export default defineConfig({
  // SPA 挂在根路径 '/'。
  base: process.env.VITE_BASE ?? '/',
  plugins: [vue()],
  // esbuild 0.28.1 起把 Safari 14.0 标记为缺少 destructuring 原生支持（实为 14.0 的边角 bug，
  // Safari 14.1 已修复）。Vite 默认 build.target('modules') 含 safari14，导致最终 transpile pass
  // 试图把 destructuring 降级，而该降级在 esbuild 中「尚未实现」从而构建失败。本项目生成代码仅用
  // 基础 destructuring，所有目标浏览器均可原生运行，故显式声明受支持以跳过该降级。
  esbuild: {
    supported: { destructuring: true },
  },
  // dev 的依赖预打包（optimizeDeps）走独立的一套 esbuild，不继承上面的顶层 esbuild
  // override，同样会撞上 safari14 降级 destructuring「尚未实现」的坑，故这里再声明一次。
  optimizeDeps: {
    esbuildOptions: {
      supported: { destructuring: true },
    },
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/ws': { target: BACKEND, changeOrigin: true, ws: true },
      '/api': { target: BACKEND, changeOrigin: true },
      '/admin/api': { target: BACKEND, changeOrigin: true },
      '/admin/crawler/api': { target: BACKEND, changeOrigin: true },
      '/admin/session': { target: BACKEND, changeOrigin: true },
      // 只代理登录 POST。后端的 GET /admin/login 渲染 frontend/dist 里的构建产物，开发机没有构建会返回 503
      // 「SPA 尚未构建」；退出登录（GET /admin/logout）也 302 到这里。GET 改由 Vite 返回 SPA，路由再跳 /login。
      '/admin/login': {
        target: BACKEND,
        changeOrigin: true,
        bypass: (req) => (req.method === 'GET' ? '/index.html' : undefined),
      },
      '/admin/logout': { target: BACKEND, changeOrigin: true },
      '/admin/change-password': { target: BACKEND, changeOrigin: true },
      '/admin/reset-password': { target: BACKEND, changeOrigin: true },
      '/poster_cache': { target: BACKEND, changeOrigin: true },
      '/static': { target: BACKEND, changeOrigin: true },
      '/openapi.json': { target: BACKEND, changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    manifest: true,
    rollupOptions: {
      input: fileURLToPath(new URL('./index.html', import.meta.url)),
      output: {
        // 框架核心拆 vendor chunk：业务代码变动时 vendor 哈希不变，利于浏览器长缓存。
        // chart.js 不并入 vendor——它仅被懒加载的 dashboard/crawler 路由用到，
        // 留独立 chunk 可继续按需加载，不拖累首屏。
        manualChunks(id) {
          if (id.includes('node_modules')) {
            if (/[\\/]node_modules[\\/](vue|vue-router|pinia|@vue)[\\/]/.test(id)) {
              return 'vendor'
            }
          }
        },
      },
    },
  },
})
