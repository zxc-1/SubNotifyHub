import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { mediaDirectoriesApi, providerLabel, rootIdOf } from '@/api/media/directories'

function fakeClient() {
  return {
    get: vi.fn().mockResolvedValue({ items: [], next_cursor: null }),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    del: vi.fn(),
  }
}

describe('网盘账号和目录接口', () => {
  it('账号列表、子目录都不走缓存；子目录带账号、父目录和游标', async () => {
    const client = fakeClient()
    const api = mediaDirectoriesApi(client as unknown as ApiClient)
    await api.cloudAccounts()
    await api.directories({ binding_id: 'b1', parent_id: '0', cursor: 'c1', limit: 100 })
    expect(
      client.get.mock.calls.map(([path, params, opts]) => [path, params, opts.noCache]),
    ).toEqual([
      ['/api/media/cloud-accounts', undefined, true],
      [
        '/api/media/directories',
        { binding_id: 'b1', parent_id: '0', cursor: 'c1', limit: 100 },
        true,
      ],
    ])
  })

  it('根目录 ID：天翼是 -11，其他网盘是 0（integrations/media_workflows/cloud_drive.py）', () => {
    expect(rootIdOf('cloud189')).toBe('-11')
    expect(rootIdOf('pan115')).toBe('0')
    expect(rootIdOf('quark')).toBe('0')
  })

  it('网盘写中文名，没见过的原样显示', () => {
    expect(providerLabel('pan115')).toBe('115')
    expect(providerLabel('cloud189')).toBe('天翼')
    // 自选链接、搜索候选里的分享也用这张表（provider_registry.py 的 connection ID）
    expect(providerLabel('baidu')).toBe('百度网盘')
    expect(providerLabel('pan123')).toBe('123 云盘')
    expect(providerLabel('mega')).toBe('mega')
  })
})
