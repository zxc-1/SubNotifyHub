// scripts/media-contract.mjs —— 原生媒体后端合同的纯函数工具，供 gen-media-types.mjs 和单测使用。
//
// 只生成 components.schemas：整份合同生成的类型约 1.1 MB，去掉错误响应也有 525 KB，
// 都超过仓库 check-added-large-files 的 500 KB 上限；请求函数在各功能的 api.ts 里手写。
// 文件头记录合同文件的 SHA-256，后端契约测试据此判断前端类型是否过期。
import { createHash } from 'node:crypto'

const HTTP_METHODS = new Set(['get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'])
const HEADER_PREFIX = '// media-contract'

export function pruneToSchemas(spec) {
  const schemas = spec?.components?.schemas ?? {}
  return { ...spec, paths: {}, components: { schemas } }
}

export function countOperations(spec) {
  let total = 0
  for (const item of Object.values(spec?.paths ?? {})) {
    for (const key of Object.keys(item ?? {})) {
      if (HTTP_METHODS.has(key)) total += 1
    }
  }
  return total
}

export function sha256Hex(bytes) {
  return createHash('sha256').update(bytes).digest('hex')
}

export function contractHeader({ sha256, paths, operations }) {
  return [
    '// 由 scripts/gen-media-types.mjs 从原生媒体后端合同生成，不要手改；合同变了就重新运行 pnpm gen:media-types。',
    `${HEADER_PREFIX}-sha256: ${sha256}`,
    `${HEADER_PREFIX}-paths: ${paths}`,
    `${HEADER_PREFIX}-operations: ${operations}`,
    '',
  ].join('\n')
}

export function parseContractHeader(text) {
  const read = (name) => {
    const match = new RegExp(`^${HEADER_PREFIX}-${name}: (\\S+)$`, 'm').exec(text)
    return match ? match[1] : null
  }
  const sha256 = read('sha256')
  const paths = read('paths')
  const operations = read('operations')
  if (!sha256 || paths === null || operations === null) return null
  return { sha256, paths: Number(paths), operations: Number(operations) }
}
