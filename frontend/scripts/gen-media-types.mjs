#!/usr/bin/env node
/**
 * scripts/gen-media-types.mjs —— 从原生媒体后端合同生成 src/types/media.generated.ts
 *
 * 只保留 components.schemas（原因见 media-contract.mjs）。合同路径默认是仓库的
 * docs/contracts/native-media-backend-v1.openapi.json，可用 MEDIA_CONTRACT 指定：
 *   MEDIA_CONTRACT=/tmp/out/native-media-backend-v1.openapi.json pnpm gen:media-types
 * 合同由后端导出：python -m tools.export_media_workflows_contract --output-dir <目录>
 */
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import openapiTS, { astToString } from 'openapi-typescript'
import { contractHeader, countOperations, pruneToSchemas, sha256Hex } from './media-contract.mjs'

const FRONTEND_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const DEFAULT_CONTRACT = resolve(
  FRONTEND_ROOT,
  '../docs/contracts/native-media-backend-v1.openapi.json',
)
const OUTPUT = resolve(FRONTEND_ROOT, 'src/types/media.generated.ts')
const SIZE_LIMIT_BYTES = 500 * 1024

const input = resolve(process.env.MEDIA_CONTRACT || DEFAULT_CONTRACT)
if (!existsSync(input)) {
  console.error(`[gen-media-types] 找不到合同文件：${input}`)
  console.error('[gen-media-types] 先在后端导出合同，再用 MEDIA_CONTRACT 指向导出的 openapi.json。')
  process.exit(1)
}

const bytes = readFileSync(input)
const spec = JSON.parse(bytes.toString('utf8'))
const ast = await openapiTS(pruneToSchemas(spec))
const header = contractHeader({
  sha256: sha256Hex(bytes),
  paths: Object.keys(spec.paths ?? {}).length,
  operations: countOperations(spec),
})
const output = header + astToString(ast)
writeFileSync(OUTPUT, output)

const size = Buffer.byteLength(output)
console.log(`[gen-media-types] ${input} → ${OUTPUT}（${size} 字节）`)
if (size > SIZE_LIMIT_BYTES) {
  console.error(`[gen-media-types] 生成文件超过 ${SIZE_LIMIT_BYTES} 字节，提交会被大文件钩子拦下。`)
  process.exit(1)
}
