// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import type { IncomingMessage } from 'node:http'
import { join } from 'node:path'
import { loadConfigFromFile, type ProxyOptions } from 'vite'

async function devProxy(path: string): Promise<ProxyOptions> {
  const loaded = await loadConfigFromFile(
    { command: 'serve', mode: 'development' },
    join(process.cwd(), 'vite.config.ts'),
  )
  return loaded?.config.server?.proxy?.[path] as ProxyOptions
}

function bypass(proxy: ProxyOptions, method: string, accept: string): unknown {
  const req = { method, url: '/admin/login', headers: { accept } } as unknown as IncomingMessage
  return proxy.bypass?.(req, undefined, proxy)
}

describe('vite dev proxy', () => {
  it('proxies crawler BFF endpoints used by the NSFW import wizard', () => {
    const source = readFileSync(join(process.cwd(), 'vite.config.ts'), 'utf-8')

    expect(source).toContain("'/admin/crawler/api'")
  })

  it('proxies the application websocket endpoint to the backend', () => {
    const source = readFileSync(join(process.cwd(), 'vite.config.ts'), 'utf-8')

    expect(source).toMatch(
      /'\/ws':\s*\{\s*target:\s*BACKEND,\s*changeOrigin:\s*true,\s*ws:\s*true\s*\}/s,
    )
  })

  // 后端 GET /admin/login 渲染的是 frontend/dist 里的构建产物，开发机没有构建，会返回 503「SPA 尚未构建」。
  // 退出登录的 GET /admin/logout 也会 302 到这里。
  it('serves the SPA for GET /admin/login instead of proxying to the backend', async () => {
    const proxy = await devProxy('/admin/login')

    expect(bypass(proxy, 'GET', 'text/html,application/xhtml+xml')).toBe('/index.html')
    expect(bypass(proxy, 'GET', '*/*')).toBe('/index.html')
  })

  it('still proxies the login POST to the backend', async () => {
    const proxy = await devProxy('/admin/login')

    expect(proxy.target).toBe(process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:18001')
    expect(bypass(proxy, 'POST', 'application/json')).toBeUndefined()
  })
})
