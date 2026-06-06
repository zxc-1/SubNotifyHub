#!/usr/bin/env node
/**
 * scripts/dump-openapi.mjs —— 把后端 OpenAPI spec 拉到 ./openapi.json 作为 fixture
 *
 * 默认从 http://127.0.0.1:18001/openapi.json 拉；可用 BACKEND_URL 覆盖。
 * 用法：
 *   pnpm dump:openapi
 *   BACKEND_URL=http://localhost:18001 pnpm dump:openapi
 *
 * 后端必须已启动。若 CI 中无法启动后端，使用提交到仓库的 openapi.json 即可
 * （由开发者本地 dump 后提交）。
 */
import { writeFileSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const FRONTEND_ROOT = resolve(__dirname, '..')
const OUT = resolve(FRONTEND_ROOT, 'openapi.json')

const BACKEND = process.env.BACKEND_URL ?? 'http://127.0.0.1:18001'
const URL = `${BACKEND.replace(/\/+$/, '')}/openapi.json`

function sortJson(value) {
  if (Array.isArray(value)) return value.map(sortJson)
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([key, item]) => [key, sortJson(item)]),
    )
  }
  return value
}

console.log(`[dump-openapi] fetching ${URL}`)

try {
  const res = await fetch(URL)
  if (!res.ok) {
    console.error(`[dump-openapi] HTTP ${res.status} ${res.statusText}`)
    process.exit(1)
  }
  const spec = await res.json()
  const sorted = JSON.stringify(sortJson(spec), null, 2)
  writeFileSync(OUT, sorted + '\n', 'utf-8')
  const sizeKb = (sorted.length / 1024).toFixed(1)
  const paths = Object.keys(spec.paths ?? {}).length
  const schemas = Object.keys(spec.components?.schemas ?? {}).length
  console.log(`[dump-openapi] wrote ${OUT} (${sizeKb} KB, ${paths} paths, ${schemas} schemas)`)
} catch (err) {
  console.error(`[dump-openapi] failed: ${err.message ?? err}`)
  console.error(`[dump-openapi] is the backend running at ${BACKEND}?`)
  process.exit(1)
}
