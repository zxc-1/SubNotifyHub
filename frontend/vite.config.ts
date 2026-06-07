import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

const BACKEND = process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:18001'

export default defineConfig({
  // SPA 挂在根路径 '/'。
  base: process.env.VITE_BASE ?? '/',
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': { target: BACKEND, changeOrigin: true },
      '/admin/api': { target: BACKEND, changeOrigin: true },
      '/admin/login': { target: BACKEND, changeOrigin: true },
      '/admin/logout': { target: BACKEND, changeOrigin: true },
      '/admin/change-password': { target: BACKEND, changeOrigin: true },
      '/admin/reset-password': { target: BACKEND, changeOrigin: true },
      '/static': { target: BACKEND, changeOrigin: true },
      '/openapi.json': { target: BACKEND, changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    manifest: true,
    rollupOptions: {
      input: fileURLToPath(new URL('./index.html', import.meta.url)),
    },
  },
})
