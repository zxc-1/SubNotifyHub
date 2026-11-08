import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// 全局 reset 给 img / svg / canvas 写了 max-width: 100%。虚化底图要四边都溢出容器（inset: -N 加 width: calc(100% + 2N)），
// 宽度会被这条上限截回 100%：左边溢出 N，右边反而缺 N，露出一条没铺底色的竖边
// （实测发现页卡片、条目抽屉、去重分组抽屉右侧各缺 30–40px）。写了 width: calc(100% + …) 的规则要同时写 max-width: none。

const SRC = join(process.cwd(), 'src')

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) return sourceFiles(p)
    return /\.(css|vue)$/.test(p) ? [p] : []
  })
}

// .vue 只看 <style> 块，模板和脚本里的花括号不是 CSS 规则
function styleOf(file: string): string {
  const text = readFileSync(file, 'utf-8')
  if (!file.endsWith('.vue')) return text
  return [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n')
}

function offendingRules(css: string): string[] {
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, '')
  const out: string[] = []
  for (const m of clean.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const bleeds = /(^|[;\s])width\s*:\s*calc\(\s*100%\s*\+/.test(m[2])
    if (bleeds && !/max-width\s*:\s*none/.test(m[2])) out.push(m[1].trim())
  }
  return out
}

describe('bleed backdrop width', () => {
  it('往外溢出的底图不被全局 max-width: 100% 截短', () => {
    const offenders = sourceFiles(SRC).flatMap((f) => offendingRules(styleOf(f)).map((sel) => `${f.replace(SRC, 'src')}: ${sel}`))
    expect(offenders).toEqual([])
  })
})
