import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { bindingLabel, mediaDirectoriesApi, providerLabel, rootIdOf } from '@/api/media/directories'
import type { BindingView } from '@/types/media'
import { makeCloudAccount } from '../../fixtures/media/subscriptions'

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

  it('账号写「网盘 · 账号名」；没有账号名时用绑定，去掉提示里重复的网盘；都没有原样写 ID', () => {
    const accounts = [makeCloudAccount({ binding_id: 'b115', name: '主账号' })]
    // 后端的 account_hint 是「provider_id · 绑定 ID 后 6 位」（services/media_workflows/stores/library.py）
    const bindings: BindingView[] = [
      {
        binding_id: 'b115',
        provider_id: 'pan115',
        account_hint: 'pan115 · 9f3c2a',
        state: 'verified',
        credential_revision: 1,
      },
      {
        binding_id: 'gone_9f3c2a',
        provider_id: 'quark',
        account_hint: 'quark · 9f3c2a',
        state: 'verified',
        credential_revision: 1,
      },
      {
        binding_id: 'nohint',
        provider_id: 'uc',
        account_hint: null,
        state: 'verified',
        credential_revision: 1,
      },
    ]
    expect(bindingLabel('b115', accounts, bindings)).toBe('115 · 主账号')
    expect(bindingLabel('gone_9f3c2a', accounts, bindings)).toBe('夸克 · 9f3c2a')
    expect(bindingLabel('nohint', accounts, bindings)).toBe('UC · nohint')
    expect(bindingLabel('unknown', accounts, bindings)).toBe('unknown')
    expect(bindingLabel('b115', [], [])).toBe('b115')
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
