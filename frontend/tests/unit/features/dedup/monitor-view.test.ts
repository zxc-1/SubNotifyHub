// 入库监控记录的展示模型：时间、集号、标题、版本标签、评分差、处理结果、24 小时分布与统计。
// 后端只给文件路径和 Emby 的 Name，片名 / 剧名 / 版本都要从这里翻译成人话。

import { describe, expect, it } from 'vitest'
import type { DedupMediaInfo, MonitorLog } from '@/features/dedup/api'
import { changeText, deltaBadge, formatScore, hourBuckets, logDisplay, logEpisode, logTime, logVersions, monitorStats, preferredSide, resultBadge } from '@/features/dedup/monitorView'

const log = (extra: Partial<MonitorLog> = {}): MonitorLog => ({ log_id: 'l1', result: 'pending', ...extra })

describe('logTime', () => {
  it('带时区的 ISO、无时区按 UTC（与后端口径一致）、秒 / 毫秒数字都换成毫秒；缺失或无法解析为 null', () => {
    expect(logTime(log({ timestamp: '2026-10-27T08:00:00+08:00' }))).toBe(Date.UTC(2026, 9, 27, 0))
    expect(logTime(log({ timestamp: '2026-10-27T08:00:00' }))).toBe(Date.UTC(2026, 9, 27, 8))
    expect(logTime(log({ timestamp: 1793000000 }))).toBe(1793000000 * 1000)
    expect(logTime(log({ ts: 1793000000123 }))).toBe(1793000000123)
    expect(logTime(log({ timestamp: '1793000000' }))).toBe(1793000000 * 1000)
    expect(logTime(log({ timestamp: 'garbage' }))).toBeNull()
    expect(logTime(log())).toBeNull()
  })
})

describe('logEpisode', () => {
  it('从反查键或文件名取集号，补零并附中文集数；电影返回空串', () => {
    expect(logEpisode(log({ file_path: '/tv/Show/Season 1/Show.S01E12.mkv' }))).toBe('S01E12 · 第 12 集')
    expect(logEpisode(log({ file_path: '/tv/Show/Season 1/x.mkv', media_lookup_id: 'tmdb:1|S1E3' }))).toBe('S01E03 · 第 3 集')
    expect(logEpisode(log({ file_path: '/tv/莲花楼/第05集.mkv' }))).toBe('第 5 集')
    expect(logEpisode(log({ file_path: '/movies/Dune Part Two (2024)/Dune.Part.Two.2024.2160p.mkv' }))).toBe('')
  })
})

describe('logDisplay', () => {
  const tv: DedupMediaInfo = { matched: true, kind: 'tv', title: '最后生还者', year: 2023, rating: 8.6, poster_url: '/p.jpg', backdrop_url: '/b.jpg' }

  it('TMDB 命中：用片名 / 年份 / 海报', () => {
    const v = logDisplay(log({ file_path: '/tv/x/Season 1/x.S01E03.mkv', media_lookup_id: 'tmdb:100088|S01E03' }), { 'tmdb:100088|S01E03': tv })
    expect(v).toEqual({ title: '最后生还者', year: 2023, poster: '/p.jpg', kind: 'tv', episode: 'S01E03 · 第 3 集' })
  })

  it('剧集未命中：剧名取季目录上一层（去掉 {tmdb-…} / [tmdbid=…] 标签）；没有季目录取上一层目录', () => {
    const inSeason = logDisplay(log({ file_path: '/tv/The Last of Us (2023) {tmdb-100088}/Season 1/The.Last.of.Us.S01E03.2160p.mkv' }), {})
    expect(inSeason).toMatchObject({ title: 'The Last of Us', year: 2023, kind: 'tv', poster: null })
    const flat = logDisplay(log({ file_path: '/tv/莲花楼 [tmdbid=210024]/第05集.mkv', file_name: '第5集' }), {})
    expect(flat).toMatchObject({ title: '莲花楼', year: null, kind: 'tv', episode: '第 5 集' })
  })

  it('电影未命中：从文件名解析片名与年份；什么都没有时给「未命名文件」', () => {
    expect(logDisplay(log({ file_path: '/movies/Dune/Dune.Part.Two.2024.2160p.WEB-DL.mkv', file_name: 'Dune: Part Two' }), {})).toMatchObject({ title: 'Dune Part Two', year: 2024, kind: 'movie', episode: '' })
    expect(logDisplay(log(), {})).toMatchObject({ title: '未命名文件', year: null })
  })
})

describe('logVersions / changeText', () => {
  it('新版本取文件名，已有版本取 duplicate_of 的文件名；目录名里的「4K」不算', () => {
    const v = logVersions(log({ file_path: '/4K电影/Dune/Dune.2024.1080p.BluRay.x264.mkv', duplicate_of: '/movies/Dune/Dune.2024.2160p.WEB-DL.DV.HEVC.mkv' }))
    expect(v.incoming).toMatchObject({ res: '1080p', source: 'BluRay', codec: 'AVC', hdr: null })
    expect(v.existing).toMatchObject({ res: '4K', hdr: 'DV', codec: 'HEVC', source: 'WEB-DL' })
    expect(changeText(v)).toBe('4K DV → 1080p')
  })

  it('两边都认不出分辨率时不显示变化', () => {
    expect(changeText(logVersions(log({ file_path: '/x/a.mkv', duplicate_of: '/x/b.mkv' })))).toBe('')
  })

  it('分辨率与 HDR 相同时，补上第一项不同的片源 / 编码 / 音轨，不显示「1080p → 1080p」', () => {
    const source = logVersions(log({ file_path: '/m/A/A.2010.1080p.WEB-DL.H264.AAC.mkv', duplicate_of: '/m/A/A.2010.1080p.BluRay.x264.DTS-HD.MA.mkv' }))
    expect(changeText(source)).toBe('1080p · BluRay → WEB-DL')
    const codec = logVersions(log({ file_path: '/m/B/B.2023.1080p.WEB-DL.H264.AAC.mkv', duplicate_of: '/m/B/B.2023.1080p.WEB-DL.HEVC.DDP5.1.mkv' }))
    expect(changeText(codec)).toBe('1080p · HEVC → AVC')
    const remux = logVersions(log({ file_path: '/m/C/C.2014.2160p.WEB-DL.x265.HDR.mkv', duplicate_of: '/m/C/C.2014.2160p.UHD.BluRay.REMUX.HDR.HEVC.mkv' }))
    expect(changeText(remux)).toBe('4K HDR · REMUX → WEB-DL')
  })

  it('规格完全相同（或另一边认不出差异项）时写「同为 …」', () => {
    expect(changeText(logVersions(log({ file_path: '/m/D/D.2023.1080p.WEB-DL.mkv', duplicate_of: '/m/D/D.2023.1080p.mkv' })))).toBe('同为 1080p')
  })
})

describe('formatScore / deltaBadge / preferredSide', () => {
  it('分数按整数显示（与重复清理的版本对比一致）', () => {
    expect(formatScore(52.94)).toBe('53')
    expect(formatScore(67)).toBe('67')
    expect(formatScore(null)).toBe('—')
  })

  it('新版高 / 新版低 / 分数相同；缺分数时不显示也不推荐', () => {
    expect(deltaBadge(log({ new_score: 86, existing_score: 72 }))).toEqual({ text: '新版高 14 分', tone: 'up' })
    expect(deltaBadge(log({ new_score: 61.5, existing_score: 70 }))).toEqual({ text: '新版低 8 分', tone: 'down' })
    expect(deltaBadge(log({ new_score: 80, existing_score: 80 }))).toEqual({ text: '分数相同', tone: 'flat' })
    expect(deltaBadge(log({ new_score: 80 }))).toBeNull()
    expect(preferredSide(log({ new_score: 86, existing_score: 72 }))).toBe('new')
    expect(preferredSide(log({ new_score: 61, existing_score: 70 }))).toBe('old')
    expect(preferredSide(log({ new_score: 80, existing_score: 80 }))).toBeNull()
  })

  it('差值和推荐按显示出来的整数分算，不会出现「74 分 vs 74 分」却推荐一边', () => {
    const close = log({ new_score: 74.4, existing_score: 73.6 })
    expect(deltaBadge(close)).toEqual({ text: '分数相同', tone: 'flat' })
    expect(preferredSide(close)).toBeNull()
    expect(deltaBadge(log({ new_score: 67.4, existing_score: 52.9 }))).toEqual({ text: '新版高 14 分', tone: 'up' })
  })
})

describe('resultBadge', () => {
  it('处理结果 + 谁处理的；仅通知没有处理人', () => {
    expect(resultBadge(log({ result: 'detected' }))).toEqual({ text: '仅通知', tone: '', by: '' })
    expect(resultBadge(log({ result: 'merged', decided_by: 'auto' }))).toEqual({ text: '已合并', tone: 'ok', by: '自动' })
    expect(resultBadge(log({ result: 'kept_existing', decided_by: 'manual' }))).toEqual({ text: '保留旧版', tone: 'ok', by: '手动' })
    expect(resultBadge(log({ result: 'ignored', decided_by: 'manual' }))).toEqual({ text: '已忽略', tone: 'idle', by: '手动' })
    expect(resultBadge(log({ result: 'pending' }))).toEqual({ text: '待确认', tone: 'run', by: '' })
  })
})

describe('hourBuckets / monitorStats', () => {
  const NOW = Date.UTC(2026, 9, 27, 12, 30)
  const at = (hoursAgo: number, extra: Partial<MonitorLog>) => log({ timestamp: new Date(NOW - hoursAgo * 3_600_000).toISOString(), ...extra })

  it('最近 24 小时按小时分桶（旧 → 新），按待确认 / 已处理 / 仅通知 / 已忽略分类；超出窗口或没时间的丢掉', () => {
    const buckets = hourBuckets(
      [
        at(0.2, { result: 'pending' }),
        at(0.5, { result: 'kept_new' }),
        at(3.5, { result: 'detected' }),
        at(23.9, { result: 'ignored' }),
        at(25, { result: 'merged' }),
        log({ result: 'merged' }),
      ],
      NOW,
    )
    expect(buckets).toHaveLength(24)
    expect(buckets[23]).toEqual({ hoursAgo: 0, pending: 1, handled: 1, notified: 0, ignored: 0, total: 2 })
    expect(buckets[20]).toMatchObject({ hoursAgo: 3, notified: 1, total: 1 })
    expect(buckets[0]).toMatchObject({ hoursAgo: 23, ignored: 1, total: 1 })
    expect(buckets.reduce((n, b) => n + b.total, 0)).toBe(4)
  })

  it('统计：24 小时总数取后端 total；待确认取全部时间的 total；已处理含自动与手动的合并 / 保留；条数被截断时标 partial', () => {
    const day = {
      items: [log({ result: 'merged', decided_by: 'auto' }), log({ result: 'kept_new', decided_by: 'manual' }), log({ result: 'detected' }), log({ result: 'ignored', decided_by: 'manual' }), log({ result: 'pending' })],
      total: 5,
    }
    expect(monitorStats(day, 9)).toEqual({ duplicates: 5, pending: 9, handled: 2, notified: 1, ignored: 1, partial: false })
    expect(monitorStats({ ...day, total: 260 }, 9).partial).toBe(true)
  })
})
