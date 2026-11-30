// tests/unit/features/crawler/bento-tiles.test.ts —— 任务页便当格：正在抓取 / 24 小时入库 / 需要处理 / 入库节律
// 数据语义对齐后端：live_run.progress_text 是「已完成作业 / 总作业」；rhythm 是滚动 24 小时按小时分桶。

import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'

import LiveTile from '@/features/crawler/components/tasks/LiveTile.vue'
import IngestTile from '@/features/crawler/components/tasks/IngestTile.vue'
import AttentionTile from '@/features/crawler/components/tasks/AttentionTile.vue'
import RhythmTile from '@/features/crawler/components/tasks/RhythmTile.vue'
import type { Task } from '@/features/crawler/api'

const mounted: VueWrapper[] = []
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})
function track<T extends VueWrapper>(w: T): T {
  mounted.push(w)
  return w
}

function task(over: Partial<Task> = {}): Task {
  return {
    id: 't1',
    name: '每日有码新片',
    enabled: true,
    sources: ['sehuatang'],
    sections: ['亚洲有码'],
    freq: 'daily',
    lastRun: Date.now() - 3_600_000,
    lastOk: true,
    lastCount: 24,
    healthStatus: 'success',
    runStatus: 'success',
    spark: [1, 2, 3, 4, 5, 6, 24],
    ...over,
  }
}

describe('LiveTile 正在抓取', () => {
  const live = {
    plan_id: 'p1',
    plan_name: '无码区巡检',
    source: 'sehuatang',
    section: '亚洲无码',
    progress_text: '2 / 3',
    progress_pct: 58,
  }

  it('显示 LIVE、计划名、来源展示名与板块、仪表盘百分比', () => {
    const w = track(mount(LiveTile, { props: { live, lastTask: null } }))
    expect(w.text()).toContain('LIVE')
    expect(w.get('[data-test="live-name"]').text()).toBe('无码区巡检')
    expect(w.text()).toContain('SHT')
    expect(w.text()).not.toContain('sehuatang')
    expect(w.text()).toContain('亚洲无码')
    expect(w.get('[data-test="live-gauge"]').text()).toContain('58')
  })

  it('进度是作业数：显示「进度 2 / 3」，作业条逐个画（旧载荷没有运行数时算 1 个在跑）', () => {
    const w = track(mount(LiveTile, { props: { live, lastTask: null } }))
    expect(w.text()).toContain('进度 2 / 3')
    const segs = w.findAll('[data-test="live-strip"] i')
    expect(segs).toHaveLength(3)
    expect(segs.filter((p) => p.classes('ok'))).toHaveLength(2)
    expect(segs.filter((p) => p.classes('cur'))).toHaveLength(1)
  })

  it('作业条区分完成 / 失败 / 进行中 / 等待，图例写出还剩几个', () => {
    const w = track(
      mount(LiveTile, {
        props: { live: { ...live, progress_text: '7 / 12', jobs_total: 12, jobs_running: 1, jobs_failed: 1 }, lastTask: null },
      }),
    )
    const segs = w.findAll('[data-test="live-strip"] i')
    expect(segs).toHaveLength(12)
    expect(segs.filter((p) => p.classes('fail'))).toHaveLength(1)
    expect(segs.filter((p) => p.classes('wait'))).toHaveLength(4)
    expect(w.get('[data-test="live-strip-legend"]').text()).toContain('等待 4')
  })

  it('作业很多时按类别画比例块，不逐个画', () => {
    const w = track(mount(LiveTile, { props: { live: { ...live, progress_text: '12 / 60' }, lastTask: null } }))
    expect(w.findAll('[data-test="live-strip"] i').length).toBeLessThanOrEqual(4)
    expect(w.text()).toContain('进度 12 / 60')
  })

  it('显示本次已入库与已运行时长；有失败作业时单独标出', () => {
    const now = Date.parse('2026-11-09T09:15:00Z')
    const w = track(
      mount(LiveTile, {
        props: { live: { ...live, saved: 1234, jobs_failed: 2, started_ms: now - 75 * 60_000 }, lastTask: null, now },
      }),
    )
    expect(w.get('[data-test="live-saved"]').text()).toContain('1,234')
    expect(w.get('[data-test="live-elapsed"]').text()).toContain('1 小时 15 分')
    expect(w.get('[data-test="live-failed"]').text()).toContain('2')
  })

  it('没有失败作业时不标失败；旧载荷没有这些字段时不显示对应数字', () => {
    const now = Date.now()
    const w = track(mount(LiveTile, { props: { live: { ...live, saved: 0, jobs_failed: 0, started_ms: now }, lastTask: null, now } }))
    expect(w.find('[data-test="live-failed"]').exists()).toBe(false)
    expect(w.get('[data-test="live-saved"]').text()).toContain('0')
    expect(w.get('[data-test="live-elapsed"]').text()).toContain('刚开始')
    const old = track(mount(LiveTile, { props: { live, lastTask: null } }))
    expect(old.find('[data-test="live-saved"]').exists()).toBe(false)
    expect(old.find('[data-test="live-elapsed"]').exists()).toBe(false)
  })

  it('空闲时不亮 LIVE，显示上次抓取，可一键再跑', async () => {
    const w = track(mount(LiveTile, { props: { live: null, lastTask: task() } }))
    expect(w.text()).not.toContain('LIVE')
    expect(w.text()).toContain('空闲')
    expect(w.get('[data-test="live-name"]').text()).toBe('每日有码新片')
    expect(w.text()).toContain('抓到 24 条')
    await w.get('[data-test="live-run-last"]').trigger('click')
    expect(w.emitted('run')?.[0]).toEqual(['t1'])
  })

  it('一个任务都没有时给新建入口', async () => {
    const w = track(mount(LiveTile, { props: { live: null, lastTask: null } }))
    expect(w.text()).toContain('还没有抓取任务')
    await w.get('[data-test="live-create"]').trigger('click')
    expect(w.emitted('create')).toBeTruthy()
  })
})

describe('IngestTile 24 小时入库', () => {
  const daily = [
    { date: '2026-10-24', total: 80, by_source: { sht: 60, x1080x: 20 } },
    { date: '2026-10-25', total: 100, by_source: { sht: 70, x1080x: 30 } },
    { date: '2026-10-26', total: 125, by_source: { sht: 100, x1080x: 25 } },
  ]

  it('数字取最新一桶，涨跌对比前一桶', () => {
    const w = track(mount(IngestTile, { props: { daily } }))
    expect(w.get('[data-test="ingest-total"]').text()).toBe('125')
    const delta = w.get('[data-test="ingest-delta"]')
    expect(delta.text()).toContain('25%')
    expect(delta.text()).toContain('↑')
    expect(delta.classes()).not.toContain('down')
  })

  it('下降时用中性色并显示 ↓', () => {
    const w = track(mount(IngestTile, { props: { daily: [daily[1], { ...daily[2], total: 80 }] } }))
    const delta = w.get('[data-test="ingest-delta"]')
    expect(delta.text()).toContain('↓')
    expect(delta.text()).toContain('20%')
    expect(delta.classes()).toContain('down')
  })

  it('没有数据或全为 0 时走势画成虚线基线，不画贴底的发光线', () => {
    for (const daily of [[], [{ date: 'a', total: 0 }, { date: 'b', total: 0 }]]) {
      const w = track(mount(IngestTile, { props: { daily } }))
      expect(w.find('.it-line').exists()).toBe(false)
      expect(w.find('[data-test="ingest-spark-empty"]').exists()).toBe(true)
    }
    const live = track(mount(IngestTile, { props: { daily } }))
    expect(live.find('.it-line').exists()).toBe(true)
    expect(live.find('[data-test="ingest-spark-empty"]').exists()).toBe(false)
  })

  it('前一桶为 0 或没有数据时不给涨跌；空数据显示 0', () => {
    const w = track(mount(IngestTile, { props: { daily: [{ date: 'a', total: 0 }, { date: 'b', total: 5 }] } }))
    expect(w.find('[data-test="ingest-delta"]').exists()).toBe(false)
    const empty = track(mount(IngestTile, { props: { daily: [] } }))
    expect(empty.get('[data-test="ingest-total"]').text()).toBe('0')
  })
})

describe('AttentionTile 需要处理', () => {
  it('只数启用中的失败任务，写出第一个失败任务，可一键只看失败', async () => {
    const tasks = [
      task({ id: 'a', name: 'FC2 精选', healthStatus: 'failed', runStatus: 'failed', lastOk: false }),
      task({ id: 'b', name: '停用的失败', enabled: false, healthStatus: 'idle', runStatus: 'failed' }),
      task({ id: 'c' }),
    ]
    const w = track(mount(AttentionTile, { props: { tasks } }))
    expect(w.get('[data-test="attention-count"]').text()).toBe('1')
    expect(w.text()).toContain('FC2 精选')
    expect(w.text()).toContain('上次运行失败')
    await w.get('[data-test="attention-filter"]').trigger('click')
    expect(w.emitted('filter-failed')).toBeTruthy()
  })

  it('没有失败时整块转为「一切正常」', () => {
    const w = track(mount(AttentionTile, { props: { tasks: [task(), task({ id: 'x' })] } }))
    expect(w.get('[data-test="tile-attention"]').classes()).toContain('is-ok')
    expect(w.text()).toContain('一切正常')
    expect(w.find('[data-test="attention-filter"]').exists()).toBe(false)
  })
})

describe('RhythmTile 入库节律', () => {
  it('24 根放射柱，当前小时点亮，中心是高峰时段', () => {
    const rhythm = Array.from({ length: 24 }, (_, h) => (h === 21 ? 40 : 5))
    const w = track(mount(RhythmTile, { props: { rhythm, nowHour: 9 } }))
    const bars = w.findAll('[data-test="rhythm-bar"]')
    expect(bars).toHaveLength(24)
    expect(bars[9].classes()).toContain('now')
    expect(bars[8].classes()).not.toContain('now')
    expect(w.get('[data-test="rhythm-peak"]').text()).toBe('21:00')
  })

  it('钟旁写峰值每小时条数与有入库的小时数', () => {
    const rhythm = Array.from({ length: 24 }, (_, h) => (h === 21 ? 40 : h < 6 ? 0 : 5))
    const w = track(mount(RhythmTile, { props: { rhythm, nowHour: 9 } }))
    expect(w.get('[data-test="rhythm-max"]').text()).toContain('40')
    expect(w.get('[data-test="rhythm-active"]').text()).toContain('18')
  })

  it('没有数据时中心显示「—」，旁边的数字也是「—」', () => {
    const w = track(mount(RhythmTile, { props: { rhythm: [], nowHour: 3 } }))
    expect(w.get('[data-test="rhythm-peak"]').text()).toBe('—')
    expect(w.text()).toContain('暂无数据')
    expect(w.get('[data-test="rhythm-max"]').text()).toContain('—')
    expect(w.get('[data-test="rhythm-active"]').text()).toContain('—')
  })
})
