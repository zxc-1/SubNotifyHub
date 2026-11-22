// 版本质量标签：从文件名解析分辨率 / HDR / 编码 / 片源 / 音轨，用于版本对比和卡片徽标。
// 规则与后端 quality_scorer / scanner 的检测一致（例如 UHD 视为 4K、.DV. 视为杜比视界）。

import { describe, expect, it } from 'vitest'
import { parseQuality, parseTitleYear } from '@/features/media/quality'

// 片名 + 年份兜底：TMDB 没配置或还没返回时，卡片标题也不显示整串文件名
describe('parseTitleYear', () => {
  it.each([
    ['流浪地球2 (2023) - 2160p.WEB-DL.HEVC.DDP5.1.mkv', '流浪地球2', 2023],
    ['封神第一部：朝歌风云 (2023) - 2160p.WEB-DL.HDR.HEVC', '封神第一部：朝歌风云', 2023],
    ['Blade.Runner.2049.2017.1080p.BluRay.REMUX.AVC.TrueHD.Atmos.7.1-EPSiLON.mkv', 'Blade Runner 2049', 2017],
    ['Inception.2010.1080p.BluRay.x264.DTS-HD.MA.5.1-FGT', 'Inception', 2010],
    ['1917.2019.2160p.UHD.BluRay.mkv', '1917', 2019],
    ['Creation.of.the.Gods.I.2023.1080p.WEB-DL.H264.AAC-HHWEB.mkv', 'Creation of the Gods I', 2023],
    ['Black.Mirror.S06E01.Joan.Is.Awful.2160p.NF.WEB-DL.mkv', 'Black Mirror', null],
    ['最后生还者 – S01E09 – 寻找光明 – 2160p.WEB-DL.DV.HDR.H.265.mkv', '最后生还者', null],
    ['千与千寻 (2001) - 1080p', '千与千寻', 2001],
  ])('%s → %s (%s)', (name, title, year) => {
    expect(parseTitleYear(name)).toEqual({ title, year })
  })

  it('解析不出片名时原样返回去掉扩展名的文件名', () => {
    expect(parseTitleYear('2160p.mkv')).toEqual({ title: '2160p', year: null })
  })
})

describe('parseQuality', () => {
  it('识别 4K REMUX 杜比视界与 TrueHD Atmos', () => {
    expect(parseQuality('沙丘2 (2024) - 2160p.UHD.BluRay.REMUX.DV.HEVC.TrueHD.Atmos.mkv')).toEqual({
      res: '4K',
      hdr: 'DV',
      codec: 'HEVC',
      source: 'REMUX',
      audio: 'TrueHD Atmos',
    })
  })

  it('HDR10+ 优先于 HDR，DDP 归一为 DDP 5.1', () => {
    expect(parseQuality('Dune.Part.Two.2024.2160p.WEB-DL.DV.HDR10+.DDP5.1.Atmos.H.265-FLUX.mkv')).toMatchObject({
      res: '4K',
      hdr: 'DV',
      codec: 'HEVC',
      source: 'WEB-DL',
      audio: 'Atmos',
    })
    expect(parseQuality('Show.S01E01.2160p.WEB-DL.HDR10+.DDP5.1.H.265.mkv')).toMatchObject({ hdr: 'HDR10+', audio: 'DDP 5.1' })
  })

  it('x264 / H264 归为 AVC，没有 HDR 标记时为 null', () => {
    expect(parseQuality('流浪地球2 (2023) - 1080p.BluRay.x264.DTS.mkv')).toEqual({
      res: '1080p',
      hdr: null,
      codec: 'AVC',
      source: 'BluRay',
      audio: 'DTS',
    })
  })

  it('DTS-HD MA 不被误判成普通 DTS；FLAC / AAC 正常识别', () => {
    expect(parseQuality('Blade.Runner.2049.2017.1080p.BluRay.REMUX.AVC.DTS-HD.MA.7.1.mkv').audio).toBe('DTS-HD MA')
    expect(parseQuality('Spirited.Away.2001.1080p.BluRay.x265.10bit.FLAC-CMCT.mkv').audio).toBe('FLAC')
    expect(parseQuality('三体.S01E05.2023.1080p.WEB-DL.H264.AAC-OurTV.mkv').audio).toBe('AAC')
  })

  it('信息不足时各项为 null，不猜', () => {
    expect(parseQuality('千与千寻 (2001) - 1080p.mkv')).toEqual({ res: '1080p', hdr: null, codec: null, source: null, audio: null })
    expect(parseQuality('')).toEqual({ res: null, hdr: null, codec: null, source: null, audio: null })
  })

  it('单词边界：片名里的字母组合不会被当成标签（如 Avatar 不是 AVC，Heaven 不是 HEVC）', () => {
    expect(parseQuality('Avatar.The.Way.of.Water.2022.mkv').codec).toBeNull()
    expect(parseQuality('Heaven.Knows.mkv').codec).toBeNull()
  })
})
