import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { mediaDirectoriesApi } from '@/api/media/directories'
import { mediaOrganizationApi } from '@/api/media/organization'

function fakeClient() {
  return {
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    del: vi.fn(),
  }
}

describe('整理规则接口（TMDB 智能目录）', () => {
  it('参考、字典、旧格式规则、导出都不走缓存；字典名、导出格式进路径和查询参数', async () => {
    const client = fakeClient()
    const api = mediaOrganizationApi(client as unknown as ApiClient)
    await api.reference()
    await api.dictionary('tv-genres')
    await api.legacyRules()
    await api.exportDocument('mediahelp')
    await api.nativeRules()
    expect(
      client.get.mock.calls.map(([path, params, opts]) => [path, params, opts.noCache]),
    ).toEqual([
      ['/api/media/organization/reference', undefined, true],
      ['/api/media/organization/reference/tv-genres', undefined, true],
      ['/api/media/organization/legacy-rules', undefined, true],
      ['/api/media/organization/export', { format: 'mediahelp' }, true],
      // 旧格式读不出来时（原生规则在别处改过）拿版本号和条数
      ['/api/media/organization/rules', undefined, true],
    ])
  })

  it('整体保存旧格式规则用 PUT 带版本；导入用 POST 带版本和文档；都是写意图', () => {
    const api = mediaOrganizationApi(fakeClient() as unknown as ApiClient)
    const rules = {
      日韩剧: {
        media_types: ['tv' as const],
        path: '剧集/日韩',
        priority: 1,
        title_style: 'simple',
      },
    }
    const save = api.saveLegacyRulesIntent(5, rules, '保存 TMDB 智能目录')
    expect([save.method, save.path, save.description]).toEqual([
      'PUT',
      '/api/media/organization/legacy-rules',
      '保存 TMDB 智能目录',
    ])
    expect(save.body).toEqual({ expected_revision: 5, tmdbDirectoryConfig: rules })
    const document = { version: '1.0' as const, exportTime: '', tmdbDirectoryConfig: rules }
    const imported = api.importIntent(5, document, '导入 TMDB 智能目录')
    expect([imported.method, imported.path]).toEqual(['POST', '/api/media/organization/import'])
    expect(imported.body).toEqual({ expected_revision: 5, document })
    // 两次意图各有自己的幂等键
    expect(save.key).not.toBe(imported.key)
  })
})

describe('网盘账号的默认目录', () => {
  it('PATCH /cloud-accounts/{id} 带账号版本和新的默认目录，ID 要转义', () => {
    const api = mediaDirectoriesApi(fakeClient() as unknown as ApiClient)
    const intent = api.accountIntent('b 115', 3, { default_root_id: '2345' }, '改默认目录：主账号')
    expect([intent.method, intent.path, intent.description]).toEqual([
      'PATCH',
      '/api/media/cloud-accounts/b%20115',
      '改默认目录：主账号',
    ])
    expect(intent.body).toEqual({ expected_revision: 3, default_root_id: '2345' })
  })
})
