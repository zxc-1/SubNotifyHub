import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const root = process.cwd()

function read(path: string): string {
  return readFileSync(join(root, path), 'utf-8')
}

describe('non-dashboard page scrollbars', () => {
  it('hides main scrollbars on config/crawler/dedup pages', () => {
    const configCss = read('src/features/config/config.css')
    const crawlerCss = read('src/features/crawler/crawler.css')
    const dedupCss = read('src/features/dedup/dedup.css')
    const shellCss = read('src/styles/shell.css')

    expect(configCss).toMatch(/\.legacy-page-config\s*\{[^}]*scrollbar-width:\s*none/s)
    expect(configCss).toMatch(/\.legacy-page-config::-webkit-scrollbar\s*\{[^}]*display:\s*none/s)
    expect(crawlerCss).toMatch(/\.legacy-page-crawler\s*\{[^}]*scrollbar-width:\s*none/s)
    expect(crawlerCss).toMatch(/\.legacy-page-crawler::-webkit-scrollbar\s*\{[^}]*display:\s*none/s)
    expect(dedupCss).toMatch(/\.legacy-page-dedup\s*\{[^}]*scrollbar-width:\s*none/s)
    expect(dedupCss).toMatch(/\.legacy-page-dedup::-webkit-scrollbar\s*\{[^}]*display:\s*none/s)

    for (const pageClass of ['legacy-page-config', 'legacy-page-crawler', 'legacy-page-dedup']) {
      expect(shellCss).toMatch(
        new RegExp(`html:has\\(body \\.${pageClass}\\)[^{]*\\{[^}]*scrollbar-width:\\s*none`, 's'),
      )
      expect(shellCss).toMatch(
        new RegExp(`body:has\\(\\.${pageClass}\\)[^{]*\\{[^}]*scrollbar-width:\\s*none`, 's'),
      )
      expect(shellCss).toMatch(
        new RegExp(`html:has\\(body \\.${pageClass}\\)::-webkit-scrollbar[^{]*\\{[^}]*display:\\s*none`, 's'),
      )
    }
  })
})
