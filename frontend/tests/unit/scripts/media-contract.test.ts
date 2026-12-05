import { describe, expect, it } from 'vitest'
import {
  contractHeader,
  countOperations,
  parseContractHeader,
  pruneToSchemas,
  sha256Hex,
} from '../../../scripts/media-contract.mjs'

const spec = {
  openapi: '3.1.0',
  info: { title: 'native', version: '1' },
  paths: {
    '/api/media/jobs': { get: {}, post: {}, parameters: [] },
    '/media/play/{id}': { get: {}, head: {} },
  },
  components: {
    schemas: { JobView: { type: 'object', properties: { job_id: { type: 'string' } } } },
    responses: { NotFound: { description: 'x' } },
  },
}

describe('pruneToSchemas', () => {
  it('清空 paths，只留 components.schemas，不改原对象', () => {
    const pruned = pruneToSchemas(spec)
    expect(pruned.paths).toEqual({})
    expect(pruned.components).toEqual({ schemas: spec.components.schemas })
    expect(pruned.openapi).toBe('3.1.0')
    expect(Object.keys(spec.paths)).toHaveLength(2)
    expect(spec.components.responses).toBeDefined()
  })

  it('合同没有 components 时返回空的 schemas', () => {
    expect(pruneToSchemas({ openapi: '3.1.0', paths: {} }).components).toEqual({ schemas: {} })
  })
})

describe('countOperations', () => {
  it('只数 HTTP 方法，不数 parameters 这类字段', () => {
    expect(countOperations(spec)).toBe(4)
  })
})

describe('contractHeader / parseContractHeader', () => {
  const digest = sha256Hex('{"openapi":"3.1.0"}')

  it('sha256Hex 返回 64 位小写十六进制', () => {
    expect(digest).toMatch(/^[0-9a-f]{64}$/)
    expect(sha256Hex(new TextEncoder().encode('{"openapi":"3.1.0"}'))).toBe(digest)
  })

  it('文件头记录摘要和数量，不含生成时间，可以原样解析回来', () => {
    const header = contractHeader({ sha256: digest, paths: 2, operations: 4 })
    expect(header).not.toMatch(/\d{4}-\d{2}-\d{2}/)
    expect(contractHeader({ sha256: digest, paths: 2, operations: 4 })).toBe(header)
    expect(parseContractHeader(`${header}export interface components {}\n`)).toEqual({
      sha256: digest,
      paths: 2,
      operations: 4,
    })
  })

  it('没有文件头时解析结果为 null', () => {
    expect(parseContractHeader('export interface components {}\n')).toBeNull()
  })
})
