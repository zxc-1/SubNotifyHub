#!/usr/bin/env node
// 合并 5 个旧子页的 CSS partial，并加 .legacy-page-<page> namespace 前缀，
// 输出到 src/assets/legacy/<page>.bundle.css。Page.vue 只 import 这一个 bundle。
//
// 重跑：pnpm run build:legacy-css

import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const LEGACY_ROOT = path.join(__dirname, '../src/assets/legacy')

// 从旧 admin_<page>/style.css 的 @import 顺序抄录；crawler 的 tasks.css 内部
// 还 @import 了 tasks-hero/insights/table，这里手动展平。
const ORDER = {
  dashboard: ['tokens', 'base', 'buttons', 'forms', 'hero', 'services', 'charts', 'posters', 'modals', 'responsive'],
  hotlist: ['tokens', 'base', 'buttons', 'forms', 'filterBar', 'modals', 'hero', 'tabs', 'subCard', 'builtins', 'defaults', 'drawer', 'dock', 'responsive'],
  config: ['tokens', 'base', 'buttons', 'forms', 'hero', 'rail', 'workspace', 'dock', 'modals', 'responsive'],
  dedup: ['tokens', 'base', 'buttons', 'forms', 'modals', 'hero', 'tabs', 'duplicates', 'monitor', 'settings', 'tables', 'drawer', 'dock', 'responsive'],
  crawler: ['tokens', 'base', 'buttons', 'forms', 'wall', 'tasks', 'tasks-hero', 'tasks-insights', 'tasks-table', 'charts', 'modals', 'responsive'],
}

for (const page of Object.keys(ORDER)) {
  const prefix = `.legacy-page-${page}`
  const order = ORDER[page]
  const parts = []
  for (const name of order) {
    const fpath = path.join(LEGACY_ROOT, page, `${name}.css`)
    if (!fs.existsSync(fpath)) {
      console.warn(`skip missing: ${fpath}`)
      continue
    }
    const raw = fs.readFileSync(fpath, 'utf8')
    // crawler/tasks.css 自己 @import 了 hero/insights/table，因为已经在 order 里手动加了，
    // 这里要把 tasks.css 里的 @import 行删掉，免得 Vite 重复加载或报路径错。
    const cleaned = raw.replace(/@import\s+url\(['"]\.\/(tasks-hero|tasks-insights|tasks-table)\.css['"]\);?/g, '')
    parts.push(`/* ===== ${page}/${name}.css ===== */\n${prefixCss(cleaned, prefix)}`)
  }
  // 行尾 trim：与 prettier --write 输出一致，避免 lint-staged 循环弄脏 worktree。
  const out = parts.join('\n\n').replace(/[ \t]+$/gm, '')
  const outPath = path.join(LEGACY_ROOT, `${page}.bundle.css`)
  fs.writeFileSync(outPath, out)
  console.log(`wrote ${path.relative(LEGACY_ROOT, outPath)} (${out.length} bytes)`)
}

// === CSS namespace prefixer =================================================
// 思路：
//   - 用栈跟踪 { } 嵌套层级
//   - 跟踪 @keyframes 块：里面的 keyframe selector 不加前缀
//   - 跟踪 @media/@supports 块：里面的 ruleset selector 仍要加前缀
//   - :root / html / body 这类顶级选择器映射到 prefix（让 wrapper 元素成为变量作用域根）
//   - 其他选择器加 `prefix ` 前缀
function prefixCss(css, prefix) {
  let out = ''
  let buf = ''
  let depth = 0
  // atStack[i] = 'keyframes' | 'media' | 'block' (rule body)
  const atStack = []

  function inKeyframes() {
    return atStack.some(x => x === 'keyframes')
  }

  for (let k = 0; k < css.length; k++) {
    const ch = css[k]
    const next = css[k + 1]
    // 跳过注释（不进入 selector buf，但保留原文输出）
    if (ch === '/' && next === '*') {
      const end = css.indexOf('*/', k + 2)
      const block = end === -1 ? css.slice(k) : css.slice(k, end + 2)
      out += block
      k = end === -1 ? css.length : end + 1
      continue
    }
    if (ch === '{') {
      const sel = buf.trim()
      buf = ''
      if (depth === 0) {
        // 顶层
        if (/^@keyframes\b/i.test(sel) || /^@-webkit-keyframes\b/i.test(sel)) {
          atStack.push('keyframes')
          out += sel + ' {'
        } else if (/^@(media|supports|document)\b/i.test(sel)) {
          atStack.push('media')
          out += sel + ' {'
        } else if (/^@(font-face|page|charset|import|namespace|counter-style|property)\b/i.test(sel)) {
          atStack.push('block')
          out += sel + ' {'
        } else if (sel.startsWith('@')) {
          atStack.push('block')
          out += sel + ' {'
        } else {
          atStack.push('block')
          out += prefixSelectorList(sel, prefix) + ' {'
        }
      } else {
        // 嵌套：要么在 @media 内（depth=1）需要前缀，要么在 @keyframes 内（不加）
        const top = atStack[atStack.length - 1]
        if (top === 'media') {
          // @media { ruleset; ruleset }，ruleset selector 仍加前缀
          if (sel.startsWith('@')) {
            atStack.push('block')
            out += sel + ' {'
          } else {
            atStack.push('block')
            out += prefixSelectorList(sel, prefix) + ' {'
          }
        } else if (inKeyframes()) {
          // 关键帧 selector（0%, from, to）不加
          atStack.push('block')
          out += sel + ' {'
        } else {
          // 其他嵌套（应不存在于普通 CSS）
          atStack.push('block')
          out += sel + ' {'
        }
      }
      depth++
    } else if (ch === '}') {
      out += buf + '}'
      buf = ''
      atStack.pop()
      depth--
    } else {
      buf += ch
    }
  }
  out += buf
  return out
}

function prefixSelectorList(selectorList, prefix) {
  return selectorList
    .split(',')
    .map(s => {
      const t = s.trim()
      if (!t) return ''
      // :root → prefix (变量作用域映射)
      if (t === ':root') return prefix
      // :root[data-theme="light"] / :root[..] X → :root[..] [X 改写]
      //   主题属性必须留在 :root(=<html>) 上；后续 X 部分按规则改写：
      //   - body 单独 / body.X / body[..] / body::X → 保留 body（全局 body 规则作用真实 body）
      //   - 其它 → 拼 prefix 做 namespace
      if (t.startsWith(':root')) {
        const m = t.match(/^:root((?:\[[^\]]*\]|::?[\w-]+|\.[\w-]+|#[\w-]+)*)([\s>+~].*)?$/)
        if (m) {
          const rootSuffix = m[1] || ''
          const rest = (m[2] || '').trim()
          if (!rest) return `:root${rootSuffix} ${prefix}`
          if (rest === 'body' || /^body[.:\[]/.test(rest)) {
            return `:root${rootSuffix} ${rest}`
          }
          return `:root${rootSuffix} ${prefix} ${rest}`
        }
      }
      // html / html.foo → prefix / prefix.foo  (wrapper 等价于 html 上下文)
      if (t === 'html') return prefix
      if (/^html[.:]/.test(t)) return prefix + t.slice(4)
      // body 单独 / body.modal-open / body.scrolled / body.dashboard-home-frame 等
      //   状态 class 必须挂真实 body 才能让滚动锁、scrolled topbar、dashboard 全屏背景生效。
      //   全局 body 规则（背景、字体）也保持作用真实 body —— wrapper 通过继承拿到字体/颜色 token。
      if (t === 'body') return 'body'
      if (/^body[.:\[]/.test(t)) return t
      // 全局 reset: * / *::before / *::after → prefix *...
      if (t === '*' || t.startsWith('*::') || t.startsWith('*:')) return `${prefix} ${t}`
      // 默认：在前面拼 prefix
      return `${prefix} ${t}`
    })
    .filter(Boolean)
    .join(',\n')
}
