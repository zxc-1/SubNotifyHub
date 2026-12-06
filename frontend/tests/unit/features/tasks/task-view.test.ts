import { describe, expect, it } from 'vitest'
import {
  attentionAction,
  attentionReason,
  cancelConfirm,
  dedupCard,
  deliveryKindLabel,
  deliveryStateLabel,
  durationText,
  durationsText,
  originLabel,
  originOptions,
  rapidCard,
  schedulerFacts,
  until,
} from '@/features/tasks/taskView'
import { formatDateTime } from '@/utils/format'
import { makeDedupTask, makeHealth, makeJob, makeRapidTask } from '../../../fixtures/media/jobs'

const NOW = Date.parse('2026-12-04T12:00:00Z')

describe('「需要处理」卡片', () => {
  it('每张卡只给一个推荐动作，按后端给的 actions 决定', () => {
    const review = makeJob({ state: 'waiting_review', actions: { resume: true } })
    expect(attentionAction(review)).toEqual({ action: 'resume', label: '确认后继续' })
    const failed = makeJob({ state: 'failed', actions: { retry: true } })
    expect(attentionAction(failed)).toEqual({ action: 'retry', label: '重试' })
    const blocked = makeJob({ state: 'failed', actions: { retry: false } })
    expect(attentionAction(blocked)).toEqual({ action: 'inspect', label: '查看详情' })
    const unsure = makeJob({
      state: 'reconciling',
      effects: { verified_files: 0, committed_artifacts: 0, unknown_operations: 2 },
    })
    expect(attentionAction(unsure)).toEqual({ action: 'inspect', label: '查看待核实项' })
  })

  it('原因：失败写错误信息和码，待核实写项数', () => {
    const failed = makeJob({
      state: 'failed',
      error: { code: 'LEASE_LOST', message: '执行租约丢失' },
    })
    expect(attentionReason(failed)).toBe('执行租约丢失（LEASE_LOST）')
    const unsure = makeJob({
      state: 'waiting_review',
      effects: { verified_files: 0, committed_artifacts: 0, unknown_operations: 3 },
    })
    expect(attentionReason(unsure)).toBe('有 3 项结果待核实，核实前不能继续')
    expect(attentionReason(makeJob({ state: 'waiting_review' }))).toBe('等你确认后继续')
    const partial = makeJob({ state: 'partial_success', actions: { retry: true } })
    expect(attentionReason(partial)).toBe('部分完成，可以重试没完成的部分')
    expect(attentionReason(makeJob({ state: 'partial_success' }))).toBe('部分完成')
  })
})

describe('调度条', () => {
  it('列出执行中、排队、最早排队、过期租约、待核实；有问题的标警告色', () => {
    const health = makeHealth({
      job_counts: { running: 1, queued: 3, waiting_retry: 1 },
      worker: { active: 2, capacity: 1, last_tick_at: null },
      oldest_queued_at: '2026-12-04T11:30:00Z',
      stale_lease_count: 2,
      pending_unknown_count: 0,
    })
    // 上限取 worker.capacity；worker.active 是 worker 循环数，比上限多一个（留给取消、核实）
    const facts = Object.fromEntries(schedulerFacts(health, NOW).map((f) => [f.key, f]))
    expect(facts.running.value).toBe('1 / 1')
    expect(facts.queued.value).toBe('4')
    expect(facts.oldest.value).toBe('30 分钟前')
    expect(facts.stale.value).toBe('2')
    expect(facts.stale.tone).toBe('warning')
    expect(facts.unknown.tone).toBe('neutral')
  })

  it('执行中的上限跟着 /health 的 worker.capacity 走', () => {
    const health = makeHealth({ job_counts: { running: 2 }, worker: { active: 4, capacity: 3, last_tick_at: null } })
    const facts = Object.fromEntries(schedulerFacts(health, NOW).map((f) => [f.key, f]))
    expect(facts.running.value).toBe('2 / 3')
  })

  it('worker.capacity 不是正整数时只写正在跑的个数，不拿 worker 循环数当上限', () => {
    for (const capacity of [0, -1, 1.5, Number.NaN, undefined as unknown as number]) {
      const health = makeHealth({ job_counts: { running: 1 }, worker: { active: 2, capacity, last_tick_at: null } })
      const facts = Object.fromEntries(schedulerFacts(health, NOW).map((f) => [f.key, f]))
      expect(facts.running.value, `capacity=${capacity}`).toBe('1')
    }
  })

  it('没有排队时最早排队写「无」；定时器暂停时写明', () => {
    const health = makeHealth({ oldest_queued_at: null, scheduler_paused: true })
    const facts = Object.fromEntries(schedulerFacts(health, NOW).map((f) => [f.key, f]))
    expect(facts.oldest.value).toBe('无')
    expect(facts.scheduler.value).toBe('已暂停')
    expect(facts.scheduler.tone).toBe('warning')
  })
})

describe('格式', () => {
  it('时长按秒、分、小时写', () => {
    expect(durationText(4_000)).toBe('4 秒')
    expect(durationText(90_000)).toBe('1 分 30 秒')
    expect(durationText(2 * 3600_000 + 5 * 60_000)).toBe('2 小时 5 分')
  })

  it('取消前的确认：媒体任务写明已保存的文件不会删掉，秒传和去重各写各的', () => {
    expect(cancelConfirm(makeJob({ task_name: '绝命毒师' }))).toEqual({
      title: '取消「绝命毒师」？',
      message: '已经保存到网盘的文件不会删掉。在跑的任务会先核实已经发出的操作，再停下来。',
      okText: '取消任务',
      cancelText: '不取消',
      danger: true,
    })
    const rapid = cancelConfirm(makeRapidTask({ display_name: '沙丘2.mkv' }))
    expect(rapid.title).toBe('取消「沙丘2.mkv」？')
    expect(rapid.message).toBe('已在传输中的任务会尽力中止。')
    const dedup = cancelConfirm(makeDedupTask())
    expect(dedup.title).toBe('停止重复检测扫描？')
    expect(dedup.okText).toBe('停止扫描')
  })

  it('耗时分执行和总计；两者一样时只写执行', () => {
    expect(durationsText(240_000, 360_000)).toBe('执行 4 分 · 总计 6 分')
    expect(durationsText(90_000, 90_000)).toBe('执行 1 分 30 秒')
  })

  it('调度条里的相对时间带上绝对时间，悬停能看', () => {
    const health = makeHealth({
      oldest_queued_at: '2026-12-04T11:30:00Z',
      scheduler_last_tick_at: '2026-12-04T11:58:00Z',
    })
    const facts = Object.fromEntries(schedulerFacts(health, NOW).map((f) => [f.key, f]))
    expect(facts.oldest.title).toBe(formatDateTime('2026-12-04T11:30:00Z'))
    expect(facts.scheduler.title).toBe(formatDateTime('2026-12-04T11:58:00Z'))
    expect(facts.queued.title).toBeUndefined()
  })

  it('投递状态：Emby 的 sent 只写「已请求刷新」，通知写「已发送」', () => {
    expect(deliveryStateLabel('sent', 'emby.refresh')).toBe('已请求刷新')
    expect(deliveryStateLabel('sent', 'notify')).toBe('已发送')
    expect(deliveryStateLabel('unknown', 'notify')).toBe('结果未知')
    expect(deliveryStateLabel('weird', 'notify')).toBe('weird')
    // 分项（各通知渠道）和计数里会出现这个状态（后端 ports/notification_delivery.py）
    expect(deliveryStateLabel('rejected_before_send', 'notify')).toBe('发送前被拒')
    expect(deliveryKindLabel('emby.refresh')).toBe('Emby 刷新')
    expect(deliveryKindLabel('notify')).toBe('通知')
  })

  it('延后任务写还有多久', () => {
    expect(until(NOW + 20_000, NOW)).toBe('马上')
    expect(until(NOW + 10 * 60_000, NOW)).toBe('10 分钟后')
    expect(until(NOW + 3 * 3600_000, NOW)).toBe('3 小时后')
    expect(until(NOW + 2 * 86400_000, NOW)).toBe('2 天后')
  })

  it('来源有中文名的用中文，没有的原样', () => {
    expect(originLabel('admin_api')).toBe('后台')
    expect(originLabel('scheduler')).toBe('定时')
    expect(originLabel('brand_new')).toBe('brand_new')
  })

  it('来源按后端的取值（001_core.sql 的 CHECK）：TG 是 tg，不是 telegram；每个都有中文名', () => {
    // 后端 mw_jobs.origin 只能是这 8 个
    const backend = [
      'admin_api',
      'tg',
      'forward',
      'rex',
      'hotlist',
      'scheduler',
      'import',
      'system',
    ]
    expect(originOptions()).toEqual(backend)
    for (const origin of backend) expect(originLabel(origin)).not.toBe(origin)
    expect(originLabel('tg')).toBe('TG Bot')
    expect(originLabel('hotlist')).toBe('热榜')
    expect(originLabel('system')).toBe('系统')
  })

  it('秒传卡片：状态中文名、来源网盘、字节进度', () => {
    const card = rapidCard(
      makeRapidTask({ progress_bytes: 512 * 1024 ** 2, total_bytes: 1024 ** 3 }),
    )
    expect(card.stateLabel).toBe('上传中')
    expect(card.percent).toBe(50)
    expect(card.progressText).toBe('512.00 MB / 1.00 GB')
  })

  it('秒传卡片标题优先用后端给的显示名，没有时写来源网盘', () => {
    expect(rapidCard(makeRapidTask({ display_name: '沙丘2.2024.mkv' })).title).toBe(
      '沙丘2.2024.mkv',
    )
    expect(rapidCard(makeRapidTask({ display_name: null })).title).toBe('夸克转存')
    expect(rapidCard(makeRapidTask({ display_name: '  ' })).title).toBe('夸克转存')
  })

  it('外部任务卡的色调跟着各自的状态走，不是一律当成在跑', () => {
    const rapid = (native_state: string) => rapidCard(makeRapidTask({ native_state })).tone
    expect(rapid('uploading')).toBe('info')
    expect(rapid('pending')).toBe('neutral')
    expect(rapid('awaiting_confirmation')).toBe('warning')
    expect(rapid('failed')).toBe('danger')
    const dedup = (native_state: string) => dedupCard(makeDedupTask({ native_state })).tone
    expect(dedup('running')).toBe('info')
    expect(dedup('pending')).toBe('neutral')
    expect(dedup('paused')).toBe('warning')
    expect(dedup('brand_new')).toBe('neutral')
  })

  it('去重卡片：扫描数和百分比', () => {
    const card = dedupCard(makeDedupTask({ scanned_count: 10, total_count: 40, progress: 25 }))
    expect(card.stateLabel).toBe('扫描中')
    expect(card.percent).toBe(25)
    expect(card.progressText).toBe('10 / 40 个文件')
  })
})
