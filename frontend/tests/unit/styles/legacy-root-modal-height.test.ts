import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// Modal.vue 会给弹窗根节点加上 `legacy-page legacy-page-<feature>`，让弹窗吃到对应页面的 token。
// 所以页面根类上的 `height: 100%` 也会命中弹窗，把它撑到 max-height（实测规则弹窗、添加订阅弹窗
// 内容只需 ~470px 却被撑到 810px，下方大片空白）。页面根类上的高度规则必须排除 .modal。

const SRC = join(process.cwd(), 'src')

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) return cssFiles(p)
    return p.endsWith('.css') ? [p] : []
  })
}

function offendingRules(css: string): string[] {
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, '')
  const out: string[] = []
  for (const m of clean.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selectors = m[1].split(',').map((s) => s.trim())
    const bareRoot = selectors.find((s) => /^\.legacy-page(-[a-z]+)?$/.test(s))
    if (bareRoot && /(^|[;\s])height\s*:\s*100%/.test(m[2])) out.push(bareRoot)
  }
  return out
}

describe('legacy page root height', () => {
  it('不让页面根类的 height:100% 命中弹窗根节点', () => {
    const offenders = cssFiles(SRC).flatMap((f) =>
      offendingRules(readFileSync(f, 'utf-8')).map((sel) => `${f.replace(SRC, 'src')}: ${sel}`),
    )
    expect(offenders).toEqual([])
  })
})
