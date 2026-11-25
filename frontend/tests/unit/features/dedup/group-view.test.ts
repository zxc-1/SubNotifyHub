// 重复组的展示模型：存储位置、保留项判定、集号、标题与版本标签。
// 存储位置要和片源分开：现状把 source（REMUX / WEB-DL）裸放在末尾，看起来像「存在哪里」。

import { describe, expect, it } from 'vitest'
import type { GroupListItem } from '@/features/dedup/api'
import { episodeMarker, groupDisplay, isRecommendedFile, isTvGroup, mediaKeyOf, sortVersions, storageLocation, versionTags } from '@/features/dedup/groupView'

describe('sortVersions', () => {
  it('保留版本在最前，其余按质量分从高到低；同分保持原顺序；不改入参', () => {
    const files = [
      { file_id: 'low', path: '', size: 1, quality_score: 40 },
      { file_id: 'keep', path: '', size: 1, quality_score: 70 },
      { file_id: 'high', path: '', size: 1, quality_score: 90 },
      { file_id: 'tie-a', path: '', size: 1, quality_score: 40 },
      { file_id: 'none', path: '', size: 1 },
    ]

    expect(sortVersions(files, 'keep').map((f) => f.file_id)).toEqual(['keep', 'high', 'low', 'tie-a', 'none'])
    expect(files.map((f) => f.file_id)).toEqual(['low', 'keep', 'high', 'tie-a', 'none'])
  })
})

describe('storageLocation', () => {
  it('按 data_source 与 .strm 区分 115 / STRM / 本地', () => {
    expect(storageLocation({ file_id: 'a', path: '/影视库/电影/a.mkv', size: 1, data_source: '115' })).toEqual({ kind: '115', label: '115', hint: '115 网盘' })
    expect(storageLocation({ file_id: 'b', path: '/media/strm/电影/a.strm', size: 1, data_source: 'emby' })).toEqual({ kind: 'strm', label: 'STRM', hint: 'STRM 链接文件' })
    expect(storageLocation({ file_id: 'c', path: '/volume1/影视/a.mkv', size: 1, data_source: 'emby' })).toEqual({ kind: 'local', label: '本地', hint: 'NAS 本地文件' })
  })
})

describe('isRecommendedFile', () => {
  it('认 is_recommended、组的 recommended_file_id 和旧字段 recommend=keep', () => {
    expect(isRecommendedFile({ file_id: 'a', path: '', size: 0, is_recommended: true }, null)).toBe(true)
    expect(isRecommendedFile({ file_id: 'b', path: '', size: 0 }, 'b')).toBe(true)
    expect(isRecommendedFile({ file_id: 'c', path: '', size: 0, recommend: 'keep' }, null)).toBe(true)
    expect(isRecommendedFile({ file_id: 'd', path: '', size: 0 }, 'x')).toBe(false)
  })
})

describe('episodeMarker', () => {
  it('优先从 media_id 的集号后缀取，其次从标题', () => {
    expect(episodeMarker({ media_id: 'tmdb:208627|S01E03', representative_title: '繁花' })).toBe('S01E03')
    expect(episodeMarker({ media_id: 'tmdb:1', representative_title: '小谢尔顿 (2017) – S03E19 – 第 19 集' })).toBe('S03E19')
    expect(episodeMarker({ media_id: 'tmdb:693134', representative_title: '沙丘2 (2024)' })).toBe('')
  })
})

describe('mediaKeyOf', () => {
  const item = (media_id: string, media_lookup_id?: string | null): GroupListItem => ({ group_id: 'g', file_count: 2, total_size: 1, reclaimable_size: 1, media_id, media_lookup_id })

  it('取后端给的反查键（剧集带 |tv），不是 media_id；没有键时为空串', () => {
    expect(mediaKeyOf(item('tmdb:94029', 'tmdb:94029|tv'))).toBe('tmdb:94029|tv')
    expect(mediaKeyOf(item('tmdb:1', ' tmdb:1 '))).toBe('tmdb:1')
    expect(mediaKeyOf(item('', null))).toBe('')
    expect(mediaKeyOf(item('tmdb:1'))).toBe('')
  })
})

describe('isTvGroup', () => {
  const base = { group_id: 'g', file_count: 2, total_size: 1, reclaimable_size: 1, media_type: 'movie', representative_title: '庆余年 第01集' }

  it('集号、扫描类型、反查键的 |tv、TMDB 判定为剧集，任一成立都算剧集', () => {
    expect(isTvGroup({ ...base, media_id: 'tmdb:1|S01E01' }, undefined)).toBe(true)
    expect(isTvGroup({ ...base, media_type: 'tv' }, undefined)).toBe(true)
    expect(isTvGroup({ ...base, media_type: 'series' }, undefined)).toBe(true)
    expect(isTvGroup({ ...base, media_lookup_id: 'tmdb:94029|tv' }, undefined)).toBe(true)
    expect(isTvGroup(base, { matched: true, kind: 'tv', title: '庆余年', year: 2019, rating: null, poster_url: null, backdrop_url: null })).toBe(true)
  })

  it('都不成立时按电影', () => {
    expect(isTvGroup({ ...base, media_lookup_id: 'tmdb:693134' }, undefined)).toBe(false)
    expect(isTvGroup(base, { matched: true, kind: 'movie', title: '沙丘2', year: 2024, rating: null, poster_url: null, backdrop_url: null })).toBe(false)
  })
})

describe('groupDisplay', () => {
  const group = { group_id: 'g', file_count: 2, total_size: 3, reclaimable_size: 1, media_id: 'tmdb:335984', representative_title: 'Blade.Runner.2049.2017.1080p.BluRay.REMUX' }

  it('TMDB 命中时用片名 + 年份 + 海报，未命中时从文件名解析', () => {
    expect(groupDisplay(group, { matched: true, kind: 'movie', title: '银翼杀手2049', year: 2017, rating: 8, poster_url: '/p.jpg', backdrop_url: '/b.jpg' })).toEqual({
      title: '银翼杀手2049',
      year: 2017,
      poster: '/p.jpg',
      backdrop: '/b.jpg',
    })
    expect(groupDisplay(group, undefined)).toEqual({ title: 'Blade Runner 2049', year: 2017, poster: null, backdrop: null })
  })

  it('本地 poster_url 优先于 TMDB 海报（本地图不走外网）', () => {
    const local = { ...group, poster_url: '/admin/api/dedup/poster?path=x' }
    expect(groupDisplay(local, { matched: true, kind: 'movie', title: 't', year: 1, rating: null, poster_url: '/tmdb.jpg', backdrop_url: null }).poster).toBe('/admin/api/dedup/poster?path=x')
  })
})

describe('versionTags', () => {
  it('后端给了分辨率 / 编码 / 片源就用后端的，HDR 与音轨从文件名补', () => {
    expect(
      versionTags({ file_id: 'f', path: '/a/Dune.Part.Two.2024.2160p.WEB-DL.DV.HDR10+.DDP5.1.Atmos.H.265-FLUX.mkv', size: 1, resolution: '4K', codec: 'HEVC', source: 'WEB-DL' }),
    ).toEqual({ res: '4K', hdr: 'DV', codec: 'HEVC', source: 'WEB-DL', audio: 'Atmos' })
  })

  it('STRM 的画质信息在 name（MediaHelp 播放 URL 的 fileName）里，路径只有 .strm', () => {
    const f = {
      file_id: 'f',
      path: '/media/strm/电影/流浪地球2 (2023)/流浪地球2 (2023) - 2160p.WEB-DL.HEVC.DDP5.1.strm',
      name: 'shareVideoPlayUrl?fileName=%E6%B5%81%E6%B5%AA%E5%9C%B0%E7%90%832%20(2023)%20-%202160p.WEB-DL.HEVC.DDP5.1.mkv',
      size: 1,
    }
    expect(versionTags(f)).toMatchObject({ res: '4K', codec: 'HEVC', source: 'WEB-DL', audio: 'DDP 5.1' })
  })
})
