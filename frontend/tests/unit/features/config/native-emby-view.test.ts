// Emby 原生卡片的显示规则：草稿、只交改过的字段、校验、状态说明、条目同步的说法。
import { describe, expect, it } from 'vitest'
import {
  EMBY_EVENTS,
  embyChanges,
  embyDraftOf,
  embyStatus,
  syncSummary,
  validateEmby,
} from '@/features/config/components/native/embyNative'
import { makeEmbyServer, makeUnsavedEmbyServer } from '../../../fixtures/media/integrations'

const NOW = Date.parse('2026-12-06T10:00:00Z')

describe('Emby 原生设置的草稿', () => {
  it('事件按后端的顺序列出七种，写中文（emby_servers.py 的 LABELS）', () => {
    expect(EMBY_EVENTS.map((e) => [e.value, e.label])).toEqual([
      ['library.new', '新入库'],
      ['playback.start', '开始播放'],
      ['playback.stop', '停止播放'],
      ['playback.pause', '暂停播放'],
      ['item.rate', '评分'],
      ['user.authenticated', '登录成功'],
      ['user.authenticationfailed', '登录失败'],
    ])
  })

  it('合并窗口 0 是不合并：草稿关掉合并，秒数先放默认的 15', () => {
    expect(embyDraftOf(makeEmbyServer({ aggregate_seconds: 0 }))).toMatchObject({
      merge: false,
      seconds: '15',
    })
    expect(embyDraftOf(makeEmbyServer({ aggregate_seconds: 40 }))).toMatchObject({
      merge: true,
      seconds: '40',
    })
  })

  it('只交改过的字段；事件按后端顺序；关掉合并交 0', () => {
    const view = makeEmbyServer({ aggregate_seconds: 15 })
    const draft = embyDraftOf(view)
    expect(embyChanges(view, draft)).toEqual({})

    draft.events = ['user.authenticated', 'library.new']
    draft.merge = false
    draft.delete_strm = true
    draft.name = '  客厅 Emby  '
    expect(embyChanges(view, draft)).toEqual({
      events: ['library.new', 'user.authenticated'],
      aggregate_seconds: 0,
      delete_strm: true,
      name: '客厅 Emby',
    })
  })

  it('事件只是顺序不同不算改过；合并开着时秒数改了才交', () => {
    const view = makeEmbyServer({
      events: ['library.new', 'playback.start'],
      aggregate_seconds: 15,
    })
    const draft = embyDraftOf(view)
    draft.events = ['playback.start', 'library.new']
    expect(embyChanges(view, draft)).toEqual({})
    draft.seconds = '60'
    expect(embyChanges(view, draft)).toEqual({ aggregate_seconds: 60 })
    // 后端存的顺序是上次交的顺序，可能不是规范顺序：也按集合比
    const stored = makeEmbyServer({ events: ['playback.start', 'library.new'] })
    expect(embyChanges(stored, embyDraftOf(stored))).toEqual({})
  })

  it('没保存过时也只交改过的（其余后端按默认值补）', () => {
    const view = makeUnsavedEmbyServer()
    const draft = embyDraftOf(view)
    draft.enabled = true
    expect(embyChanges(view, draft)).toEqual({ enabled: true })
  })

  it('校验：名字不能空、不超过 200 字；开着合并时秒数是 1–3600 的整数', () => {
    const draft = embyDraftOf(makeEmbyServer())
    expect(validateEmby(draft)).toEqual({})
    draft.name = '   '
    draft.seconds = '0'
    expect(validateEmby(draft)).toEqual({
      name: '要填一个名字，通知里会写它',
      seconds: '填 1 到 3600 之间的整数秒',
    })
    draft.name = 'x'.repeat(201)
    draft.seconds = '2.5'
    expect(validateEmby(draft).name).toBe('最多 200 个字')
    expect(validateEmby(draft).seconds).toBe('填 1 到 3600 之间的整数秒')
    draft.seconds = '3601'
    expect(validateEmby(draft).seconds).toBe('填 1 到 3600 之间的整数秒')
    draft.seconds = ''
    expect(validateEmby(draft).seconds).toBe('填 1 到 3600 之间的整数秒')
    // 关着合并时秒数不用填
    draft.merge = false
    expect(validateEmby(draft).seconds).toBeUndefined()
  })
})

describe('Emby 原生设置的状态', () => {
  it('没配 Emby 地址和 Key：保存不了，先去上面填', () => {
    expect(embyStatus(makeEmbyServer({ configured: false }))).toEqual({
      badge: '没配 Emby',
      tone: 'warn',
      note: '先在上面填好 Emby 地址和 API Key 并保存，这里才能保存。',
    })
  })

  it('没保存过：推送照旧走现在的通知', () => {
    expect(embyStatus(makeUnsavedEmbyServer())).toMatchObject({ badge: '没接管', tone: 'idle' })
    expect(embyStatus(makeUnsavedEmbyServer()).note).toContain('照旧走现在的通知')
  })

  it('保存过：开着是已接管，停用时推送一律忽略', () => {
    expect(embyStatus(makeEmbyServer())).toMatchObject({ badge: '已接管', tone: 'ok' })
    const off = embyStatus(makeEmbyServer({ enabled: false }))
    expect(off).toMatchObject({ badge: '已停用', tone: 'warn' })
    expect(off.note).toContain('一律忽略')
  })
})

describe('条目同步的说法（/health 的 emby_sync）', () => {
  const server = 'f3a9c1e2d4b54c0d8e7f6a5b4c3d2e1f'

  it('还没跑过、正在跑', () => {
    expect(syncSummary(undefined, server, NOW)).toEqual({ text: '还没同步过', tone: 'idle' })
    expect(syncSummary({ active: true, last_tick_at: null }, server, NOW)).toEqual({
      text: '还没同步过',
      tone: 'idle',
    })
  })

  it('上次的结果：对上这台服务器的那一条', () => {
    const raw = {
      active: true,
      last_tick_at: '2026-12-06T09:55:00Z',
      error_code: null,
      results: [{ server_id: server, scanned: 1280, observed: 42 }],
    }
    expect(syncSummary(raw, server, NOW)).toEqual({
      text: '5 分钟前：读了 1280 个条目，对上 42 个本项目生成的 STRM',
      tone: 'ok',
    })
    // 换过服务器时可能还有旧服务器的结果：认这台的
    const both = {
      ...raw,
      results: [
        { server_id: 'old-server', scanned: 9, observed: 9 },
        { server_id: server, scanned: 1280, observed: 42 },
      ],
    }
    expect(syncSummary(both, server, NOW).text).toContain('读了 1280 个条目')
  })

  it('失败写原因；没有结果是没开同步删除（定时同步跳过）', () => {
    expect(
      syncSummary(
        { last_tick_at: '2026-12-06T09:55:00Z', error_code: 'EMBY_SYNC_FAILED', results: [] },
        server,
        NOW,
      ),
    ).toEqual({ text: '5 分钟前同步失败：同步 Emby 失败', tone: 'err' })
    expect(
      syncSummary(
        {
          last_tick_at: '2026-12-06T09:55:00Z',
          error_code: null,
          results: [{ server_id: server, error_code: 'UPSTREAM_ERROR' }],
        },
        server,
        NOW,
      ),
    ).toEqual({ text: '5 分钟前同步失败：上游服务没有完成请求', tone: 'err' })
    expect(
      syncSummary(
        { last_tick_at: '2026-12-06T09:55:00Z', error_code: null, results: [] },
        server,
        NOW,
      ),
    ).toEqual({ text: '没开同步删除，定时同步跳过了', tone: 'idle' })
  })
})
