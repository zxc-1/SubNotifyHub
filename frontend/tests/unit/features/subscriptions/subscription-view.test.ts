import { describe, expect, it } from 'vitest'
import {
  batchEditSummary,
  batchRunItemView,
  candidateDecision,
  cellState,
  inSelection,
  lastRunText,
  liveRun,
  nextRunText,
  originBadge,
  outcomeLabel,
  posterHue,
  progressView,
  reasonText,
  searchSourceLabel,
  sourceValidation,
  sourceWarningText,
  subscriptionStatus,
  subscriptionTitle,
} from '@/features/subscriptions/subscriptionView'
import {
  makeBatchRunItem,
  makeItem,
  makeManualSource,
  makeMovieSubscription,
  makeSubscription,
} from '../../../fixtures/media/subscriptions'

const NOW = Date.parse('2026-12-04T12:00:00Z')

describe('订阅卡片', () => {
  it('名称用 display_name 优先', () => {
    expect(subscriptionTitle(makeSubscription({ display_name: '老白' }))).toBe('老白')
    expect(subscriptionTitle(makeSubscription({ display_name: '  ' }))).toBe('绝命毒师')
    expect(subscriptionTitle(makeSubscription())).toBe('绝命毒师')
  })

  it('状态：归档 > 已完成 > 暂停 > 启用（自动暂停的完结剧写已完成）', () => {
    const status = (o: Parameters<typeof makeSubscription>[0]) =>
      subscriptionStatus(makeSubscription(o)).label
    expect(status({ lifecycle: 'archived', completion: 'complete' })).toBe('已归档')
    expect(status({ lifecycle: 'paused', completion: 'complete' })).toBe('已完成')
    expect(status({ lifecycle: 'paused', completion: 'incomplete' })).toBe('已暂停')
    expect(status({ lifecycle: 'active', completion: 'unknown' })).toBe('启用中')
    expect(subscriptionStatus(makeSubscription({ lifecycle: 'paused' })).tone).toBe('warning')
  })

  it('进度：已保存 / 想要；想要为 null 时写总集数未知，不算百分比', () => {
    const tv = progressView(makeSubscription())
    expect(tv).toMatchObject({ verified: 40, wanted: 62, strm: 38, unknown: 1 })
    expect(tv.ratio).toBeCloseTo(40 / 62)
    expect(tv.text).toBe('40 / 62 集')
    const open = progressView(
      makeSubscription({
        completion: 'unknown',
        progress: { wanted: null, verified: 5, strm_committed: 5, unknown: 0 },
      }),
    )
    expect(open.ratio).toBeNull()
    expect(open.text).toBe('已保存 5 集 · 总集数未知')
  })

  it('电影的进度只说保存了没有', () => {
    expect(progressView(makeMovieSubscription()).text).toBe('已保存')
    const missing = makeMovieSubscription({
      progress: { wanted: 1, verified: 0, strm_committed: 0, unknown: 0 },
    })
    expect(progressView(missing).text).toBe('还没保存')
  })

  it('上次结果写中文；没见过的值是错误码时用错误码表的说法，再没有就原样显示', () => {
    expect(outcomeLabel('no_update')).toBe('没有更新')
    expect(outcomeLabel('search_incomplete')).toBe('搜索不完整')
    expect(outcomeLabel('updated')).toBe('有更新')
    expect(outcomeLabel('complete')).toBe('已追齐')
    expect(outcomeLabel('TARGET_SPACE_LOW')).toBe('目标网盘剩余空间不足')
    expect(outcomeLabel('BRAND_NEW_CODE')).toBe('BRAND_NEW_CODE')
    expect(outcomeLabel(null)).toBeNull()
  })

  it('来源标记按后端的 created_origin；后台手动建的写手动，榜单建的写来自榜单', () => {
    expect(originBadge('admin_api')).toBe('手动')
    expect(originBadge('tg')).toBe('TG')
    expect(originBadge('forward')).toBe('Forward')
    expect(originBadge('hotlist')).toBe('来自榜单')
    expect(originBadge('import')).toBe('导入')
    expect(originBadge('weird')).toBe('weird')
  })

  it('下次运行：定时关着写未开启；有时间写还有多久', () => {
    expect(nextRunText(makeSubscription({ schedule: { enabled: false } }), NOW)).toBe('定时未开启')
    expect(nextRunText(makeSubscription({ next_run_at: '2026-12-04T16:00:00Z' }), NOW)).toBe(
      '4 小时后',
    )
    expect(nextRunText(makeSubscription({ next_run_at: null }), NOW)).toBe('还没排上')
    // 暂停、归档时后端不排定时（next_run_at 为空），不能写成「还没排上」
    expect(nextRunText(makeSubscription({ lifecycle: 'paused', next_run_at: null }), NOW)).toBe(
      '暂停中，不定时运行',
    )
    expect(nextRunText(makeSubscription({ lifecycle: 'archived' }), NOW)).toBe('已归档，不再运行')
  })

  it('当前任务：最新一轮还没结束才显示；上次运行写结果和多久以前', () => {
    expect(liveRun(makeSubscription({ latest_job_state: 'running' }))).toMatchObject({
      label: '进行中',
      tone: 'info',
    })
    expect(liveRun(makeSubscription({ latest_job_state: 'queued' }))?.label).toBe('排队中')
    expect(liveRun(makeSubscription({ latest_job_state: 'succeeded' }))).toBeNull()
    expect(liveRun(makeSubscription({ latest_job_state: null }))).toBeNull()
    expect(lastRunText(makeSubscription(), NOW)).toBe('有更新 · 2 小时前')
    expect(lastRunText(makeSubscription({ last_outcome: null }), NOW)).toBe('2 小时前')
    expect(lastRunText(makeSubscription({ last_outcome: null, last_run_at: null }), NOW)).toBeNull()
  })

  it('没有海报时按 TMDB ID 取底色：同一部每次一样，在 0～359 之间', () => {
    expect(posterHue(1396)).toBe(posterHue(1396))
    expect(posterHue(1396)).not.toBe(posterHue(438631))
    for (const id of [0, 1, 1396, 438631, 9_999_999]) {
      expect(posterHue(id)).toBeGreaterThanOrEqual(0)
      expect(posterHue(id)).toBeLessThan(360)
    }
  })

  it('批量结果：数成功的；失败的逐个写名称和原因', () => {
    const titles: Record<string, string> = { sub_a: '绝命毒师', sub_c: '沙丘' }
    const summary = batchEditSummary(
      [
        { subscription_id: 'sub_a', status: 'updated', revision: 4 },
        { subscription_id: 'sub_c', status: 'failed', reason: 'JOB_ALREADY_ACTIVE' },
        { subscription_id: 'sub_x', status: 'failed', reason: 'BRAND_NEW_CODE' },
      ],
      (id) => titles[id] ?? null,
    )
    expect(summary.updated).toBe(1)
    expect(summary.failed).toEqual([
      { subscription_id: 'sub_c', title: '沙丘', reason: '已经有任务在跑' },
      { subscription_id: 'sub_x', title: 'sub_x', reason: 'BRAND_NEW_CODE' },
    ])
  })
})

describe('季集矩阵', () => {
  const selection = {
    mode: 'explicit',
    seasons: [1, 2],
    include_specials: false,
    episode_ranges: { '2': { min_episode: 3, max_episode: 8, exclude_episodes: [5] } },
  }

  it('选集范围：选了的季、每季的起止集和排除集（后端 subscriptions/selection.py 的规则）', () => {
    expect(inSelection(selection, 1, 7)).toBe(true)
    expect(inSelection(selection, 3, 1)).toBe(false)
    expect(inSelection(selection, 2, 2)).toBe(false)
    expect(inSelection(selection, 2, 3)).toBe(true)
    expect(inSelection(selection, 2, 5)).toBe(false)
    expect(inSelection(selection, 2, 9)).toBe(false)
    expect(inSelection({ mode: 'all', seasons: [], include_specials: false }, 0, 1)).toBe(false)
    expect(inSelection({ mode: 'all', seasons: [], include_specials: true }, 0, 1)).toBe(true)
    expect(inSelection({ mode: 'all', seasons: [], include_specials: false }, 4, 1)).toBe(true)
  })

  it('格子状态：已有 STRM、已保存、STRM 失败、待核实、还没播出、缺失、不在选集范围', () => {
    expect(cellState(makeItem(), true).state).toBe('strm')
    expect(cellState(makeItem({ artifact_state: 'not_requested' }), true).state).toBe('saved')
    expect(cellState(makeItem({ artifact_state: 'failed' }), true).state).toBe('strm_failed')
    expect(cellState(makeItem({ acquisition_state: 'unknown' }), true).state).toBe('unknown')
    // waiting 是选了但还没播出（播出时间未知或在以后，services/media_workflows/subscriptions/inventory.py）
    expect(cellState(makeItem({ acquisition_state: 'waiting' }), true)).toEqual({
      state: 'waiting',
      label: '还没播出',
    })
    expect(cellState(makeItem({ acquisition_state: 'wanted' }), true).state).toBe('missing')
    expect(cellState(undefined, true).state).toBe('missing')
    expect(cellState(undefined, false)).toMatchObject({ state: 'excluded', label: '不在选集范围' })
    expect(cellState(makeItem(), true).label).toBe('已有 STRM')
  })
})

describe('自选来源、搜索预览、批量运行', () => {
  it('核验状态写中文，原因有说法的用说法', () => {
    expect(sourceValidation(makeManualSource()).label).toBe('有效')
    expect(sourceValidation(makeManualSource({ validation_state: 'unchecked' })).label).toBe(
      '还没核验',
    )
    const empty = sourceValidation(
      makeManualSource({ validation_state: 'valid', reason: 'SHARE_EMPTY' }),
    )
    expect(empty).toMatchObject({ label: '有效', reason: '分享里没有文件' })
    const bad = sourceValidation(
      makeManualSource({ validation_state: 'invalid', reason: 'CREDENTIAL_UNAVAILABLE' }),
    )
    expect(bad).toMatchObject({ label: '失效', tone: 'danger', reason: '凭据不可用' })
    expect(sourceValidation(makeManualSource({ validation_state: 'transient' })).tone).toBe(
      'warning',
    )
  })

  it('原因码先查订阅这边的表，再查错误表，都没有原样显示', () => {
    expect(reasonText('SEARCH_AUTH_REQUIRED')).toBe('要先登录')
    expect(reasonText('MEDIA_TITLE_MISMATCH')).toBe('片名对不上')
    expect(reasonText('REVISION_CONFLICT')).toBe('已被其他操作修改')
    expect(reasonText('SOMETHING_NEW')).toBe('SOMETHING_NEW')
    expect(reasonText(null)).toBeNull()
  })

  it('保存设置时来源的提醒：来源写中文名，认不出的来源（#第几个）写第几个', () => {
    expect(sourceWarningText({ source: 'tg_private', code: 'SEARCH_CHANNEL_UNAVAILABLE' })).toBe(
      'TG 私有频道：频道没配好，跳过了',
    )
    expect(sourceWarningText({ source: '#3', code: 'SEARCH_SOURCE_UNSUPPORTED' })).toBe(
      '第 3 个来源：不支持这个来源，跳过了',
    )
    expect(sourceWarningText({ source: 'nullbr', code: 'SOURCE_REMOVED' })).toBe(
      'nullbr：来源已移除',
    )
  })

  it('候选的决定写中文；搜索来源按后端的 id 写中文名', () => {
    expect(candidateDecision('accepted').label).toBe('采用')
    expect(candidateDecision('rejected').label).toBe('不用')
    expect(candidateDecision('review').label).toBe('待确认')
    expect(candidateDecision('unavailable').label).toBe('不可用')
    expect(searchSourceLabel('tg_public')).toBe('TG 公开频道')
    expect(searchSourceLabel('re0')).toBe('HDHive')
    expect(searchSourceLabel('manual')).toBe('自选链接')
    expect(searchSourceLabel('brand_new')).toBe('brand_new')
  })

  it('批量运行的逐项结果：新建、复用、跳过、失败（带原因）', () => {
    expect(batchRunItemView(makeBatchRunItem()).label).toBe('已新建一轮')
    expect(batchRunItemView(makeBatchRunItem({ status: 'reused' })).label).toBe('复用进行中的一轮')
    expect(
      batchRunItemView(makeBatchRunItem({ status: 'skipped', reason: 'SUBSCRIPTION_NOT_ACTIVE' })),
    ).toMatchObject({ label: '跳过', reason: '订阅已不在启用状态' })
    expect(
      batchRunItemView(makeBatchRunItem({ status: 'failed', reason: 'TARGET_SPACE_LOW' })),
    ).toMatchObject({ label: '失败', tone: 'danger', reason: '目标网盘剩余空间不足' })
    expect(batchRunItemView(makeBatchRunItem({ status: null })).label).toBe('处理中')
  })
})
