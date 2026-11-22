import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { RapidBatchView, RapidMediaInfo, RapidTaskView } from '@/features/rapid/types'
import {
  SHARE_HOSTS,
  batchCountLabel,
  batchSummary,
  episodeTag,
  fixHint,
  groupActive,
  providerFromShareUrl,
  routeText,
  taskTitle,
} from '@/features/rapid/rapidView'

function makeTask(overrides: Partial<RapidTaskView> = {}): RapidTaskView {
  return {
    task_id: 'task-1',
    batch_id: null,
    parent_task_id: null,
    source_type: 'provider_share_entry',
    provider: 'quark_share',
    source_identity: 'native:share:fid',
    source_path: '/Movie.2024.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'pending',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 1024,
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

const MATCHED: RapidMediaInfo = { matched: true, kind: 'movie', title: '沙丘2', year: 2024, rating: 8.1, poster_url: null, backdrop_url: null }

describe('集号', () => {
  it('SxxEyy / 第N集 / EP 写法都认，电影名里的数字不当集号', () => {
    expect(episodeTag('The.Last.of.Us.S02E03.2160p.MAX.WEB-DL.mkv')).toBe('S02E03')
    expect(episodeTag('Shogun.2024.s1e4.mkv')).toBe('S01E04')
    expect(episodeTag('夜话录.E12.2026.1080p.WEB-DL.mp4')).toBe('E12')
    expect(episodeTag('凡人修仙传 第128集 4K.mp4')).toBe('第 128 集')
    expect(episodeTag('Show.EP07.1080p.mkv')).toBe('E07')
    expect(episodeTag('Dune.Part.Two.2024.2160p.UHD.BluRay.REMUX.DV.HDR.HEVC.TrueHD.Atmos.7.1.mkv')).toBe('')
    expect(episodeTag('Blade.Runner.2049.2017.1080p.x265.10bit.mkv')).toBe('')
  })
})

describe('标题', () => {
  it('TMDB 命中用片名 + 年份；没命中用原始文件名，不猜', () => {
    const t = makeTask({ source_path: '/沙丘2/Dune.Part.Two.2024.2160p.mkv' })
    expect(taskTitle(t, MATCHED)).toEqual({ title: '沙丘2', year: 2024, matched: true, file: 'Dune.Part.Two.2024.2160p.mkv' })
    expect(taskTitle(t, { ...MATCHED, matched: false, title: 'Dune Part Two' })).toEqual({
      title: 'Dune.Part.Two.2024.2160p.mkv',
      year: null,
      matched: false,
      file: 'Dune.Part.Two.2024.2160p.mkv',
    })
    expect(taskTitle(t, null).title).toBe('Dune.Part.Two.2024.2160p.mkv')
  })
})

describe('来源 → 目标', () => {
  it('来源写网盘中文名，目标写 115 目录；移动任务不暴露内部链路', () => {
    expect(routeText(makeTask())).toEqual({ from: '夸克', to: '115 根目录' })
    expect(routeText(makeTask({ provider: '123_share', target_cid: '3189472650184837221' }))).toEqual({ from: '123云盘', to: '115 目录 ···7221' })
    expect(routeText(makeTask({ source_type: 'openlist_path', provider: 'openlist', transfer_mode: 'openlist_copy' }))).toEqual({ from: 'PowerList', to: '115 根目录' })
    expect(routeText(makeTask({ status: 'moving', transfer_mode: 'openlist_move', target_cid: '987654' }))).toEqual({ from: 'PowerList', to: '115' })
  })
})

describe('进行中分组', () => {
  it('同一 batch 聚合成一行，放在第一个子任务的位置', () => {
    const a = makeTask({ task_id: 'a' })
    const b1 = makeTask({ task_id: 'b1', batch_id: 'B' })
    const c = makeTask({ task_id: 'c' })
    const b2 = makeTask({ task_id: 'b2', batch_id: 'B' })
    expect(groupActive([a, b1, c, b2])).toEqual([
      { kind: 'task', task: a },
      { kind: 'batch', batchId: 'B', tasks: [b1, b2] },
      { kind: 'task', task: c },
    ])
  })
})

describe('批量汇总', () => {
  it('有批量计数时按计数分段：已入库 → 失败 → 进行中 → 等待，单个上传中带百分比', () => {
    const up = makeTask({ task_id: 'e4', batch_id: 'b1', status: 'uploading', progress_bytes: 42, total_bytes: 100 })
    const wait = makeTask({ task_id: 'e5', batch_id: 'b1', status: 'pending' })
    const s = batchSummary([up, wait], makeBatch())
    expect(s.parts.map((p) => p.text)).toEqual(['2 已入库', '1 上传中 42%', '1 失败', '1 等待'])
    expect(s.parts.find((p) => p.text === '1 失败')?.tone).toBe('err')
    expect(s.segments.map((g) => [g.tone, g.count])).toEqual([
      ['ok', 2],
      ['err', 1],
      ['run', 1],
      ['wait', 1],
    ])
    expect(s.segments.find((g) => g.tone === 'run')?.fill).toBe(42)
    expect(s.total).toBe(5)
    expect(s.perItem).toBe(true)
  })

  it('批量计数还没取到时只按已加载的进行中子任务汇总', () => {
    const a = makeTask({ task_id: 'a', batch_id: 'b1', status: 'hashing' })
    const b = makeTask({ task_id: 'b', batch_id: 'b1', status: 'rapiding' })
    const c = makeTask({ task_id: 'c', batch_id: 'b1', status: 'pending' })
    const s = batchSummary([a, b, c], null)
    expect(s.parts.map((p) => p.text)).toEqual(['2 处理中', '1 等待'])
    expect(s.total).toBe(3)
  })

  it('集数标签：同一季写「S01 · 5 集」，剧集写「N 集」，其余写「N 个文件」', () => {
    const ep = (n: number) => makeTask({ batch_id: 'b1', source_path: `/幕府将军/Shogun.2024.S01E0${n}.2160p.mkv` })
    expect(batchCountLabel([ep(4), ep(5)], 5, null)).toBe('S01 · 5 集')
    expect(batchCountLabel([makeTask({ source_path: '/a/S01E01.mkv' }), makeTask({ source_path: '/a/S02E01.mkv' })], 20, null)).toBe('20 集')
    expect(batchCountLabel([makeTask({ source_path: '/x/第3集.mp4' })], 12, { ...MATCHED, kind: 'tv' })).toBe('12 集')
    expect(batchCountLabel([makeTask({ source_path: '/x/Movie.mkv' })], 3, MATCHED)).toBe('3 个文件')
  })

  it('子任务很多时不再一集一格，改按状态成段', () => {
    const s = batchSummary([makeTask({ batch_id: 'b1', status: 'uploading' })], makeBatch({ total_count: 120, discovered_count: 120, success_count: 80, failed_count: 4, running_count: 1 }))
    expect(s.perItem).toBe(false)
    expect(s.total).toBe(120)
    expect(s.segments.map((g) => [g.tone, g.count])).toEqual([
      ['ok', 80],
      ['err', 4],
      ['run', 1],
      ['wait', 35],
    ])
  })
})

describe('修复入口', () => {
  it('只给用户自己能修的错误指路', () => {
    expect(fixHint('TARGET_AUTH_MISSING')).toEqual({ text: '到配置页填写 115 网盘 Cookie', to: '/admin/config?service=cloud115' })
    expect(fixHint('NATIVE_ACCOUNT_UNAVAILABLE')).toEqual({ text: '到配置页「秒传」重新登录这个来源', to: '/admin/config?service=rapid' })
    expect(fixHint('NATIVE_AUTH_REQUIRED')?.to).toBe('/admin/config?service=rapid')
    expect(fixHint('TARGET_RAPID_MISS')).toBeNull()
    expect(fixHint(null)).toBeNull()
  })
})

describe('分享链接识别来源', () => {
  it('按域名认出网盘，认不出返回 null', () => {
    expect(providerFromShareUrl('https://pan.quark.cn/s/5c1f0a7e9b2d')).toBe('quark_share')
    expect(providerFromShareUrl(' https://www.123pan.com/s/Ek7Wq2 ')).toBe('123_share')
    expect(providerFromShareUrl('https://www.alipan.com/s/Aq3vR8kLmZ2')).toBe('aliyun_share')
    expect(providerFromShareUrl('https://pan.quark.cn.evil.example/s/x')).toBeNull()
    expect(providerFromShareUrl('pan.quark.cn/s/x')).toBeNull()
    expect(providerFromShareUrl('')).toBeNull()
  })

  it('域名表与后端 provider_registry 一致', () => {
    const py = readFileSync(join(process.cwd(), '../services/netdisk_rapid/provider_registry.py'), 'utf-8')
    const backend: Record<string, string[]> = {}
    for (const m of py.matchAll(/ShareProviderSpec\(\s*"([a-z0-9_]+)",\s*"[^"]*",\s*\(([^)]*)\)/g)) {
      backend[m[1]] = [...m[2].matchAll(/"([^"]+)"/g)].map((h) => h[1])
    }
    expect(Object.keys(backend).length).toBeGreaterThan(5)
    expect(SHARE_HOSTS).toEqual(backend)
  })
})
