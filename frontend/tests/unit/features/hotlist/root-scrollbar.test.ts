import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

// 热榜三页的根节点由 HotlistChrome 渲染；文档滚动条隐藏、触底不回弹靠 shell.css 里按根类写的 :has() 规则。
// 根类和这几条规则任何一边改了名，另一边都得跟上，否则热榜页会露出系统滚动条。
const read = (rel: string) => readFileSync(join(process.cwd(), rel), 'utf-8')

// 某条选择器所在的规则块里有没有这条声明（选择器列表按逗号拆开逐个比对）
function declares(css: string, selector: string, decl: RegExp): boolean {
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, '')
  return [...clean.matchAll(/([^{}]+)\{([^{}]*)\}/g)].some(
    (m) => m[1].split(',').some((s) => s.trim() === selector) && decl.test(m[2]),
  )
}

describe('hotlist root scrollbar contract', () => {
  it('热榜页根节点是 .m-page', () => {
    const chrome = read('src/features/hotlist/components/HotlistChrome.vue')
    const rootTag = chrome.slice(chrome.indexOf('<template>')).match(/<template>\s*<\w+\s+class="([^"]*)"/)

    expect(rootTag?.[1].split(/\s+/)).toContain('m-page')
  })

  it('shell.css 对 .m-page 隐藏文档滚动条、触底不回弹', () => {
    const shell = read('src/styles/shell.css')

    for (const sel of ['html:has(body .m-page)', 'body:has(.m-page)']) {
      expect(declares(shell, sel, /scrollbar-width:\s*none/)).toBe(true)
      expect(declares(shell, sel, /overscroll-behavior-y:\s*none/)).toBe(true)
      expect(declares(shell, `${sel}::-webkit-scrollbar`, /display:\s*none/)).toBe(true)
    }
  })
})
