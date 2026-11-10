// 秒传列表三区的行与卡片：进行中的单行 / 批量聚合行、需要处理的卡片、最近完成的海报格。
// 只测用户看得到、点得到的东西：标题怎么取、进度怎么画、哪些按钮在、点了发什么事件。

import { afterEach, describe, expect, it } from 'vitest'
import { mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import RapidRunRow from '@/features/rapid/components/RapidRunRow.vue'
import RapidBatchRow from '@/features/rapid/components/RapidBatchRow.vue'
import RapidAttentionCard from '@/features/rapid/components/RapidAttentionCard.vue'
import RapidDoneItem from '@/features/rapid/components/RapidDoneItem.vue'
import type { RapidBatchView, RapidMediaInfo, RapidTaskView } from '@/features/rapid/types'

function makeTask(overrides: Partial<RapidTaskView> = {}): RapidTaskView {
  return {
    task_id: 'task-1',
    batch_id: null,
    parent_task_id: null,
    source_type: 'provider_share_entry',
    provider: 'quark_share',
    source_identity: 'native:share:fid',
    source_path: '/Dune.Part.Two.2024.2160p.UHD.BluRay.REMUX.DV.HEVC.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'uploading',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 0,
    error_code: null,
    error_message: null,
    pending_reason: null,
    pending_name: null,
    created_at: '2026-10-30T00:00:00Z',
    updated_at: '2026-10-30T00:00:00Z',
    ...overrides,
  }
}

function makeBatch(overrides: Partial<RapidBatchView> = {}): RapidBatchView {
  return {
    batch_id: 'b1',
    status: 'running',
    expansion_status: 'completed',
    total_count: 5,
    discovered_count: 5,
    runnable_count: 5,
    success_count: 2,
    failed_count: 1,
    skipped_count: 0,
    running_count: 1,
    cancelled_count: 0,
    total_bytes: 0,
    processed_bytes: 0,
    created_at: '2026-10-30T00:00:00Z',
    updated_at: '2026-10-30T00:00:00Z',
    target_results: null,
    ...overrides,
  }
}

const DUNE: RapidMediaInfo = { matched: true, kind: 'movie', title: '沙丘2', year: 2024, rating: 8.1, poster_url: 'https://img.test/dune.jpg', backdrop_url: null }
const GB = 1024 ** 3

let wrapper: VueWrapper | null = null
function track<T extends VueWrapper>(w: T): T {
  wrapper = w
  return w
}
afterEach(() => {
  wrapper?.unmount()
  wrapper = null
})

describe('进行中：单个任务一行', () => {
  it('有字节进度的阶段画确定进度条：状态 · 百分比、已传 / 总大小；TMDB 命中用片名 + 年份，版本徽标来自文件名', () => {
    const task = makeTask({ progress_bytes: 21 * GB, total_bytes: 50 * GB })
    const w = track(mount(RapidRunRow, { props: { task, media: DUNE } }))

    expect(w.find('.rr-name').text()).toContain('沙丘2')
    expect(w.find('.rr-name').text()).toContain('2024')
    expect(w.find('.rr-name').attributes('title')).toBe(task.source_path.slice(1))
    expect(w.find('.rr-route').text()).toContain('夸克')
    expect(w.find('.rr-route').text()).toContain('115 根目录')
    expect(w.findAll('.m-q').map((q) => q.text())).toEqual(['4K', 'DV', 'HEVC', 'REMUX'])
    expect(w.find('.rr-status').text()).toBe('上传中 · 42%')
    const bar = w.find('[role="progressbar"]')
    expect(bar.classes()).not.toContain('is-indet')
    expect(bar.attributes('aria-valuenow')).toBe('42')
    expect(bar.find('i').attributes('style')).toContain('width: 42%')
    expect(w.find('.rr-bytes').text()).toBe('21.0 GB / 50.0 GB')
  })

  it('没有字节进度的阶段用不确定进度条，不编百分比；大小未知写「大小待定」', () => {
    const w = track(mount(RapidRunRow, { props: { task: makeTask({ status: 'probing_native', source_path: '/Movie.mkv' }) } }))

    expect(w.find('.rr-name').text()).toBe('Movie.mkv')
    expect(w.find('.rr-status').text()).toBe('探测原生')
    const bar = w.find('[role="progressbar"]')
    expect(bar.classes()).toContain('is-indet')
    expect(bar.attributes('aria-valuenow')).toBeUndefined()
    expect(w.find('.rr-bytes').text()).toBe('大小待定')
  })

  it('检查秒传这类阶段即使知道文件大小也不画百分比，只写总大小', () => {
    const w = track(mount(RapidRunRow, { props: { task: makeTask({ status: 'rapiding', progress_bytes: 0, total_bytes: 18 * GB }) } }))

    expect(w.find('.rr-status').text()).toBe('检查秒传')
    expect(w.find('[role="progressbar"]').classes()).toContain('is-indet')
    expect(w.find('.rr-bytes').text()).toBe('18.0 GB')
  })

  it('移动任务只写 PowerList → 115，不露内部来源、目录和内部文件名里的版本信息', () => {
    const task = makeTask({ status: 'moving', provider: 'openlist', transfer_mode: 'openlist_move', target_cid: '987654', progress_bytes: 2 * GB, total_bytes: 50 * GB })
    const w = track(mount(RapidRunRow, { props: { task } }))

    expect(w.find('.rr-route').text()).toContain('PowerList')
    expect(w.find('.rr-route').text()).toContain('115')
    expect(w.text()).not.toContain('987654')
    expect(w.text()).not.toContain('openlist')
    expect(w.findAll('.m-q')).toHaveLength(0)
    expect(w.find('.rr-status').text()).toBe('PowerList 传输中 · 4%')
  })

  it('可取消时点「取消」发出任务 id；点片名或「详情」打开详情；取消中按钮置灰', async () => {
    const task = makeTask({ status: 'rapiding' })
    const w = track(mount(RapidRunRow, { props: { task } }))
    const buttons = () => w.findAll('.rr-actions button')

    await buttons()[0].trigger('click')
    expect(w.emitted('cancel')).toEqual([['task-1']])
    await buttons()[1].trigger('click')
    await w.find('.rr-name').trigger('click')
    expect(w.emitted('open')).toEqual([[task], [task]])

    await w.setProps({ task: makeTask({ status: 'cancel_requested' }) })
    expect(buttons()[0].text()).toBe('取消')
    expect(buttons()[0].attributes('disabled')).toBeDefined()
  })

  it('批量展开里的子行不重复海报和来源，标题写文件名，集号单独标出', () => {
    const task = makeTask({ batch_id: 'b1', source_path: '/Shogun S01/Shogun.S01E04.2160p.WEB-DL.mkv' })
    const w = track(mount(RapidRunRow, { props: { task, media: { ...DUNE, kind: 'tv', title: '幕府将军' }, nested: true } }))

    expect(w.find('.rapid-poster').exists()).toBe(false)
    expect(w.find('.rr-route').exists()).toBe(false)
    expect(w.find('.rr-name-text').text()).toBe('Shogun.S01E04.2160p.WEB-DL.mkv')
    expect(w.find('.rapid-ep').text()).toBe('S01E04')
  })
})

describe('进行中：同一批量聚合成一行', () => {
  const SHOGUN: RapidMediaInfo = { matched: true, kind: 'tv', title: '幕府将军', year: 2024, rating: 8.6, poster_url: 'https://img.test/shogun.jpg', backdrop_url: null }
  const children = () => [
    makeTask({ task_id: 'c1', batch_id: 'b1', source_path: '/Shogun.S01E03.2160p.WEB-DL.mkv', status: 'uploading', progress_bytes: 42, total_bytes: 100 }),
    makeTask({ task_id: 'c2', batch_id: 'b1', source_path: '/Shogun.S01E05.2160p.WEB-DL.mkv', status: 'pending' }),
  ]

  it('标题取命中的片名，旁边写「S01 · 5 集」；状态一句话说清已入库 / 上传中 / 失败 / 等待，分段条一集一格', () => {
    const w = track(mount(RapidBatchRow, { props: { batchId: 'b1', tasks: children(), view: makeBatch(), media: { c1: SHOGUN } } }))

    expect(w.find('.rr-name-text').text()).toBe('幕府将军')
    expect(w.find('.rr-year').text()).toBe('2024')
    expect(w.find('.rapid-ep').text()).toBe('S01 · 5 集')
    expect(w.find('.rb-status').text()).toContain('批量转存')
    expect(w.findAll('.rb-part').map((p) => p.text())).toEqual(['2 已入库', '1 上传中 42%', '1 失败', '1 等待'])
    expect(w.find('.rb-part.tone-err').text()).toBe('1 失败')

    const segs = w.findAll('.rb-seg')
    expect(segs.map((s) => s.attributes('data-tone'))).toEqual(['ok', 'ok', 'err', 'run', 'wait'])
    expect(segs[3].find('b').attributes('style')).toContain('width: 42%')
  })

  it('子任务多时按状态成段，段长按数量', () => {
    const view = makeBatch({ total_count: 120, discovered_count: 120, success_count: 80, failed_count: 4, running_count: 3 })
    const w = track(mount(RapidBatchRow, { props: { batchId: 'b1', tasks: children(), view, media: {} } }))

    const segs = w.findAll('.rb-seg')
    expect(segs.map((s) => s.attributes('data-tone'))).toEqual(['ok', 'err', 'run', 'wait'])
    expect(segs[0].attributes('style')).toContain('flex-grow: 80')
    expect(segs[3].attributes('style')).toContain('flex-grow: 33')
  })

  it('批量视图还没取到时，按已加载的进行中子任务汇总', () => {
    const w = track(mount(RapidBatchRow, { props: { batchId: 'b1', tasks: children(), view: null, media: {} } }))

    expect(w.findAll('.rb-part').map((p) => p.text())).toEqual(['1 上传中 42%', '1 等待'])
    expect(w.find('.rr-name-text').text()).toBe('Shogun.S01E03.2160p.WEB-DL.mkv')
  })

  it('展开后子行按文件名自然序（第 2 集在第 10 集前），不跟页面的「最新在前」倒序', async () => {
    // 集号不补零：按字符串排「第10集」会排到「第2集」前面
    const tasks = [
      makeTask({ task_id: 'e10', batch_id: 'b1', source_path: '/夜话录/夜话录 第10集.mp4', status: 'pending' }),
      makeTask({ task_id: 'e05', batch_id: 'b1', source_path: '/夜话录/夜话录 第5集.mp4', status: 'pending' }),
      makeTask({ task_id: 'e02', batch_id: 'b1', source_path: '/夜话录/夜话录 第2集.mp4', status: 'uploading' }),
    ]
    const w = track(mount(RapidBatchRow, { props: { batchId: 'b1', tasks, view: makeBatch(), media: {} } }))

    await w.find('.rb-toggle').trigger('click')
    expect(w.findAll('.rapid-task-card').map((r) => r.attributes('data-task-id'))).toEqual(['e02', 'e05', 'e10'])
  })

  it('「展开」列出已加载的进行中子任务，子行可以取消、看详情；再点收起', async () => {
    const tasks = children()
    const w = track(mount(RapidBatchRow, { props: { batchId: 'b1', tasks, view: makeBatch(), media: { c1: SHOGUN } } }))
    const toggle = () => w.find('.rb-toggle')

    expect(w.findAll('.rapid-task-card')).toHaveLength(0)
    expect(toggle().attributes('aria-expanded')).toBe('false')
    await toggle().trigger('click')
    expect(toggle().attributes('aria-expanded')).toBe('true')
    expect(toggle().text()).toBe('收起')
    const rows = w.findAll('.rapid-task-card')
    expect(rows.map((r) => r.attributes('data-task-id'))).toEqual(['c1', 'c2'])

    await rows[1].find('.rr-actions button').trigger('click')
    expect(w.emitted('cancel')).toEqual([['c2']])
    await rows[0].find('.rr-name').trigger('click')
    expect(w.emitted('open')).toEqual([[tasks[0]]])

    await toggle().trigger('click')
    expect(w.findAll('.rapid-task-card')).toHaveLength(0)
  })
})

describe('需要处理：失败 / 等待确认卡片', () => {
  const mountCard = (task: RapidTaskView, media: RapidMediaInfo | null = null) =>
    track(mount(RapidAttentionCard, { props: { task, media }, global: { stubs: { RouterLink: RouterLinkStub } } }))

  it('失败卡片：人话错误 + 修复入口，主按钮重试；独立失败任务可以删除记录', async () => {
    const task = makeTask({ status: 'failed', error_code: 'TARGET_AUTH_MISSING', error_message: '115 Cookie is not configured', total_bytes: 26 * GB })
    const w = mountCard(task, DUNE)

    expect(w.find('.ac-title').text()).toContain('沙丘2')
    expect(w.find('.ac-file').text()).toBe(task.source_path.slice(1))
    expect(w.find('.ac-meta').text()).toContain('夸克')
    expect(w.find('.ac-meta').text()).toContain('26.0 GB')
    expect(w.find('.m-status').classes()).toContain('tone-err')
    expect(w.find('.ac-note').text()).toContain('115 Cookie 未填写或已失效')
    expect(w.find('.ac-note').text()).not.toContain('is not configured')
    const fix = w.findComponent(RouterLinkStub)
    expect(fix.props('to')).toBe('/admin/config?service=cloud115')
    expect(fix.text()).toBe('到配置页填写 115 网盘 Cookie')

    expect(w.find('.ac-actions .m-btn-primary').text()).toBe('重试')
    await w.find('.ac-actions .m-btn-primary').trigger('click')
    expect(w.emitted('retry')).toEqual([['task-1']])
    await w.find('[aria-label="删除失败任务"]').trigger('click')
    expect(w.emitted('delete')).toEqual([['task-1']])
    expect(w.text()).not.toContain('继续入库')
  })

  it('批量里的失败子任务不能单独删除；认不出的英文错误不原样展示；没有修复入口就不画', () => {
    const w = mountCard(makeTask({ status: 'failed', batch_id: 'b1', source_path: '/Failed.mkv', error_code: 'E_TEST', error_message: 'mock failed' }))

    expect(w.find('.ac-title').text()).toBe('Failed.mkv')
    expect(w.find('.ac-file').exists()).toBe(false)
    expect(w.find('[aria-label="删除失败任务"]').exists()).toBe(false)
    expect(w.find('.ac-note').text()).toContain('任务处理失败，请重试或检查相关配置')
    expect(w.text()).not.toContain('mock failed')
    expect(w.findComponent(RouterLinkStub).exists()).toBe(false)
  })

  it('剧集卡片标题旁带集号，同一部剧的几张失败卡能分清；电影不带', async () => {
    const shogun: RapidMediaInfo = { ...DUNE, kind: 'tv', title: '幕府将军' }
    const w = mountCard(makeTask({ status: 'failed', source_path: '/Shogun/Shogun.2024.S01E03.2160p.DSNP.WEB-DL.mkv' }), shogun)

    expect(w.find('.ac-title-text').text()).toBe('幕府将军')
    expect(w.find('.ac-ep').text()).toBe('S01E03')

    await w.setProps({ task: makeTask({ status: 'failed' }), media: DUNE })
    expect(w.find('.ac-ep').exists()).toBe(false)
  })

  it('等待确认卡片：说明继续后怎么传，主按钮继续入库，次按钮取消任务，没有重试', async () => {
    const task = makeTask({ status: 'awaiting_confirmation', source_path: '/Movie.mkv' })
    const w = mountCard(task)

    expect(w.classes()).toContain('is-warn')
    expect(w.find('.m-status').classes()).toContain('tone-warn')
    expect(w.find('.m-status').text()).toBe('等待确认')
    expect(w.find('.ac-note').text()).toContain('先尝试 115 秒传')
    expect(w.find('.ac-note').text()).toContain('未命中则通过 PowerList 传输')
    expect(w.find('.ac-actions .m-btn-primary').text()).toBe('继续入库')
    await w.find('.ac-actions .m-btn-primary').trigger('click')
    expect(w.emitted('confirm')).toEqual([['task-1']])
    const cancel = w.findAll('.ac-actions button').find((b) => b.text() === '取消任务')!
    await cancel.trigger('click')
    expect(w.emitted('cancel')).toEqual([['task-1']])
    expect(w.text()).not.toContain('重试')
    await w.findAll('.ac-actions button').find((b) => b.text() === '详情')!.trigger('click')
    expect(w.emitted('open')).toEqual([[task]])
  })
})

describe('最近完成：海报格', () => {
  it('已入库正常显示；已跳过 / 已取消去色；点开详情', async () => {
    const task = makeTask({ status: 'success', source_path: '/Success.mkv' })
    const w = track(mount(RapidDoneItem, { props: { task, media: DUNE } }))

    expect(w.classes()).not.toContain('is-muted')
    expect(w.find('.rd-title-text').text()).toBe('沙丘2')
    expect(w.find('.rd-year').text()).toBe('2024')
    expect(w.find('.rd-hit').attributes('title')).toBe('Success.mkv')
    expect(w.find('.m-status').text()).toBe('已入库')
    expect(w.find('.m-status').classes()).toContain('tone-ok')
    expect(w.find('.rapid-poster img').attributes('src')).toBe(DUNE.poster_url)
    await w.find('.rd-hit').trigger('click')
    expect(w.emitted('open')).toEqual([[task]])

    for (const status of ['skipped', 'cancelled']) {
      await w.setProps({ task: makeTask({ status }) })
      expect(w.classes(), status).toContain('is-muted')
      expect(w.find('.m-status').classes(), status).not.toContain('tone-ok')
    }
  })

  it('已清理（PowerList 复制后删了中转文件）也是已入库：不去色，状态绿色', () => {
    const w = track(mount(RapidDoneItem, { props: { task: makeTask({ status: 'cleaned' }), media: DUNE } }))

    expect(w.classes()).not.toContain('is-muted')
    expect(w.find('.m-status').text()).toBe('已清理')
    expect(w.find('.m-status').classes()).toContain('tone-ok')
  })

  it('剧集的海报角上标集号：同一部剧的几集并排时能分清；电影不标', async () => {
    const shogun: RapidMediaInfo = { ...DUNE, kind: 'tv', title: '幕府将军' }
    const w = track(mount(RapidDoneItem, { props: { task: makeTask({ status: 'success', source_path: '/Shogun/Shogun.2024.S01E02.2160p.mkv' }), media: shogun } }))

    expect(w.find('.rd-title-text').text()).toBe('幕府将军')
    expect(w.find('.rd-ep').text()).toBe('S01E02')

    await w.setProps({ task: makeTask({ status: 'success' }), media: DUNE })
    expect(w.find('.rd-ep').exists()).toBe(false)
  })

  it('没有海报的文件显示扩展名，标题是文件名', () => {
    const w = track(mount(RapidDoneItem, { props: { task: makeTask({ status: 'success', source_path: '/docs/README.txt' }) } }))

    expect(w.find('.rd-title-text').text()).toBe('README.txt')
    expect(w.find('.rd-year').exists()).toBe(false)
    expect(w.find('.rapid-poster-ext').text()).toBe('TXT')
  })
})
