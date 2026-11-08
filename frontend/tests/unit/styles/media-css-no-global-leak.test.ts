import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// 页面 CSS 是全局加载的，懒加载后不卸载：里面直接写 body / .topbar 的规则，
// 会在用户离开媒体管理后继续改写全站（亮色背景、body 过渡、顶栏滚动阴影等）。
// 这类全局规则只能放在 styles/shell.css 和 design/base.css。

const FILES = ['src/features/dedup/dedup.css', 'src/features/hotlist/hotlist.css', 'src/features/media/media.css']

function globalSelectors(css: string): string[] {
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, '')
  const out: string[] = []
  for (const m of clean.matchAll(/([^{}]+)\{/g)) {
    for (const raw of m[1].split(',')) {
      const sel = raw.trim()
      if (sel.startsWith('@')) continue
      // 只看不以页面根类开头的选择器：body / html / 裸 .topbar
      const scoped = /^(:root(\[data-theme='light'\])?\s+)?\.(legacy-page-(dedup|hotlist)|m-|media-)/.test(sel) || sel.startsWith('.m-') || sel.startsWith(':root')
      if (/(^|[\s>+~])(body|html)\b/.test(sel) || (!scoped && /(^|\s)\.topbar\b/.test(sel))) out.push(sel)
    }
  }
  return out
}

describe('媒体管理 CSS 不泄漏全局规则', () => {
  it.each(FILES)('%s 不含 body / html / 裸 .topbar 规则', (file) => {
    const css = readFileSync(join(process.cwd(), file), 'utf-8')
    expect(globalSelectors(css)).toEqual([])
  })

  it('亮色主题的 body 背景由 shell.css 统一提供', () => {
    const shell = readFileSync(join(process.cwd(), 'src/styles/shell.css'), 'utf-8')
    expect(shell).toMatch(/:root\[data-theme='light'\]\s+body\s*\{[^}]*background:/)
  })
})
