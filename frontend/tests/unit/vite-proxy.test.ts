import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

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
})
