import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { mediaDirectoriesApi } from '@/api/media/directories'
import { mediaIntegrationsApi } from '@/api/media/integrations'
import { makeCloudAccount } from '../../fixtures/media/subscriptions'
import { makeRe0Account, makeRe0Authorization } from '../../fixtures/media/integrations'

function fakeClient() {
  return {
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    del: vi.fn(),
  }
}

const summary = (intent: { method: string; path: string; body: unknown; sensitive: boolean }) => [
  intent.method,
  intent.path,
  intent.body,
  intent.sensitive,
]

describe('集成总线的原生接口', () => {
  it('读：Emby、账号用途、回收站密码、通知状态、投递、HDHive 授权都不走缓存，ID 转义', async () => {
    const client = fakeClient()
    const api = mediaIntegrationsApi(client as unknown as ApiClient)
    await api.embyServer()
    await api.recyclePassword('b 1/2')
    await api.notificationStatus()
    await api.delivery('evt/1')
    await api.re0Account()
    await api.searchSources()
    const dirs = mediaDirectoriesApi(client as unknown as ApiClient)
    await dirs.accountUsage('b 1/2')
    expect(
      client.get.mock.calls.map(([path, params, opts]) => [path, params, opts.noCache]),
    ).toEqual([
      ['/api/media/emby/server', undefined, true],
      ['/api/media/maintenance/recycle-passwords/b%201%2F2', undefined, true],
      ['/api/media/config-tools/notifications/status', undefined, true],
      ['/api/media/deliveries/evt%2F1', undefined, true],
      ['/api/media/search/re0/account', undefined, true],
      ['/api/media/search/sources', undefined, true],
      ['/api/media/cloud-accounts/b%201%2F2/usage', undefined, true],
    ])
  })

  it('网盘账号的写：添加只带网盘和名字，核对 / 设默认带版本，删除的版本和强制放查询参数', () => {
    const dirs = mediaDirectoriesApi(fakeClient() as unknown as ApiClient)
    const account = makeCloudAccount({ binding_id: 'b 1', revision: 6 })
    const create = dirs.createAccountIntent('pan115', '主账号')
    expect([...summary(create), create.description]).toEqual([
      'POST',
      '/api/media/cloud-accounts',
      { provider_id: 'pan115', name: '主账号' },
      false,
      '添加网盘账号：主账号',
    ])
    const verify = dirs.verifyAccountIntent(account, '115 · 主账号')
    expect([...summary(verify), verify.description]).toEqual([
      'POST',
      '/api/media/cloud-accounts/b%201/verify',
      { expected_revision: 6 },
      false,
      '核对网盘账号：115 · 主账号',
    ])
    const fallback = dirs.defaultAccountIntent(account, '115 · 主账号')
    expect([...summary(fallback), fallback.description]).toEqual([
      'POST',
      '/api/media/cloud-accounts/b%201/set-default',
      { expected_revision: 6 },
      false,
      '设为默认网盘账号：115 · 主账号',
    ])
    const remove = dirs.deleteAccountIntent(account, '115 · 主账号', false)
    expect([...summary(remove), remove.description]).toEqual([
      'DELETE',
      '/api/media/cloud-accounts/b%201?expected_revision=6',
      undefined,
      false,
      '删除网盘账号：115 · 主账号',
    ])
    const forced = dirs.deleteAccountIntent(account, '115 · 主账号', true)
    expect(forced.path).toBe('/api/media/cloud-accounts/b%201?expected_revision=6&force=true')
    // 同一个账号再点一次是新的意图（新的幂等键）
    expect(forced.key).not.toBe(remove.key)
  })

  it('Emby：保存带版本（没保存过是 0），核对和立即同步只带版本', () => {
    const api = mediaIntegrationsApi(fakeClient() as unknown as ApiClient)
    const save = api.embySaveIntent(0, { enabled: true, events: ['library.new'] })
    expect([...summary(save), save.description]).toEqual([
      'PATCH',
      '/api/media/emby/server',
      { expected_revision: 0, enabled: true, events: ['library.new'] },
      false,
      '保存 Emby 原生设置',
    ])
    expect(summary(api.embyVerifyIntent(3))).toEqual([
      'POST',
      '/api/media/emby/server/verify',
      { expected_revision: 3 },
      false,
    ])
    expect(summary(api.embySyncIntent(3))).toEqual([
      'POST',
      '/api/media/emby/server/sync-items',
      { expected_revision: 3 },
      false,
    ])
  })

  it('回收站密码：设置时算敏感请求，清掉时带 null', () => {
    const api = mediaIntegrationsApi(fakeClient() as unknown as ApiClient)
    const set = api.recyclePasswordIntent('b 1', 0, 'p@ss', '115 · 主账号')
    expect([...summary(set), set.description]).toEqual([
      'PUT',
      '/api/media/maintenance/recycle-passwords/b%201',
      { expected_revision: 0, password: 'p@ss' },
      true,
      '设置回收站密码：115 · 主账号',
    ])
    const clear = api.recyclePasswordIntent('b 1', 2, null, '115 · 主账号')
    expect([...summary(clear), clear.description]).toEqual([
      'PUT',
      '/api/media/maintenance/recycle-passwords/b%201',
      { expected_revision: 2, password: null },
      false,
      '清掉回收站密码：115 · 主账号',
    ])
  })

  it('测试推送：默认发给全部渠道', () => {
    const api = mediaIntegrationsApi(fakeClient() as unknown as ApiClient)
    expect(summary(api.notificationTestIntent())).toEqual([
      'POST',
      '/api/media/config-tools/notifications/test',
      { channel: 'all' },
      false,
    ])
    expect(api.notificationTestIntent('telegram').body).toEqual({ channel: 'telegram' })
  })

  it('HDHive 授权：开始和断开带账号版本，粘回的授权码带挑战版本，算敏感请求', () => {
    const api = mediaIntegrationsApi(fakeClient() as unknown as ApiClient)
    const account = makeRe0Account({ account_revision: 4 })
    expect(summary(api.re0AuthorizeIntent(account))).toEqual([
      'POST',
      '/api/media/search/re0/authorize',
      { expected_revision: 4 },
      false,
    ])
    // 后端的挑战版本从 1 开始；这里用别的数，确认带的是挑战自己的版本
    const challenge = makeRe0Authorization({ challenge_id: 're0ch_1', challenge_revision: 3 })
    expect(summary(api.re0ConfirmIntent(challenge, 'the-code', 'the-state'))).toEqual([
      'POST',
      '/api/media/search/re0/confirm',
      { challenge_id: 're0ch_1', code: 'the-code', state: 'the-state', expected_revision: 3 },
      true,
    ])
    expect(summary(api.re0DisconnectIntent(account))).toEqual([
      'POST',
      '/api/media/search/re0/disconnect',
      { expected_revision: 4 },
      false,
    ])
  })

  it('搜索来源的密钥：保存算敏感请求，撤销带现在的引用；版本号是全局配置的', () => {
    const api = mediaIntegrationsApi(fakeClient() as unknown as ApiClient)
    const save = api.credentialIntent('re0', 12, { app_secret: 's3cret' }, '保存 HDHive 应用密钥')
    expect([...summary(save), save.description]).toEqual([
      'POST',
      '/api/media/search/credentials/re0',
      { expected_revision: 12, secret: { app_secret: 's3cret' } },
      true,
      '保存 HDHive 应用密钥',
    ])
    const revoke = api.revokeCredentialIntent('re0', 13, 'ref-1', '撤销 HDHive 应用密钥')
    expect([...summary(revoke), revoke.description]).toEqual([
      'POST',
      '/api/media/search/credentials/re0/revoke',
      { expected_revision: 13, secret_ref: 'ref-1' },
      false,
      '撤销 HDHive 应用密钥',
    ])
  })
})
