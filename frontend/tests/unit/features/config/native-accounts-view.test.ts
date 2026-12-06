// 网盘账号卡片的显示规则：状态、用途、凭据从哪来。
import { describe, expect, it } from 'vitest'
import {
  accountState,
  credentialHint,
  usageText,
} from '@/features/config/components/native/cloudAccountsView'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'

describe('网盘账号的状态', () => {
  it('四种绑定状态写中文（mw_bindings 的 CHECK）；停用的一律写已停用', () => {
    expect(accountState(makeCloudAccount({ state: 'verified' }))).toEqual({
      label: '已核对',
      tone: 'ok',
    })
    expect(accountState(makeCloudAccount({ state: 'unavailable' }))).toEqual({
      label: '凭据不可用',
      tone: 'err',
    })
    expect(accountState(makeCloudAccount({ state: 'identity_changed' }))).toEqual({
      label: '登录的不是这个账号',
      tone: 'warn',
    })
    expect(accountState(makeCloudAccount({ state: 'retired', enabled: false }))).toEqual({
      label: '已停用',
      tone: 'idle',
    })
    expect(accountState(makeCloudAccount({ state: 'verified', enabled: false }))).toEqual({
      label: '已停用',
      tone: 'idle',
    })
    expect(accountState(makeCloudAccount({ state: 'mystery' }))).toEqual({
      label: 'mystery',
      tone: 'idle',
    })
  })
})

describe('账号的用途', () => {
  it('写种类和名字，最多列 3 个，其余写「等 N 项」', () => {
    expect(usageText([])).toBe('')
    expect(
      usageText([
        { kind: 'subscription', id: 's1', name: '绝命毒师' },
        { kind: 'strm_profile', id: 'p1', name: '电影 · 映射 1' },
      ]),
    ).toBe('订阅「绝命毒师」、STRM 生成配置「电影 · 映射 1」')
    expect(
      usageText([
        { kind: 'subscription', id: 's1', name: '绝命毒师' },
        { kind: 'automation', id: 'a1', name: '每日转存' },
        { kind: 'share_playback', id: 'g1', name: '分享/电影.mkv' },
        { kind: 'subscription', id: 's2', name: '黑镜' },
        { kind: 'mystery', id: 'x', name: '' },
      ]),
    ).toBe('订阅「绝命毒师」、自动任务「每日转存」、分享播放「分享/电影.mkv」等 5 项')
    // 没有名字的（自动任务没起名）写它的 ID
    expect(usageText([{ kind: 'automation', id: 'auto_1', name: '' }])).toBe('自动任务「auto_1」')
  })
})

describe('凭据从哪来', () => {
  it('115 是上面的 Cookie；夸克、UC、天翼是秒传里配的凭据', () => {
    expect(credentialHint('pan115')).toBe('上面的 115 Cookie')
    expect(credentialHint('quark')).toBe('秒传里配的夸克凭据')
    expect(credentialHint('cloud189')).toBe('秒传里配的天翼凭据')
  })
})
