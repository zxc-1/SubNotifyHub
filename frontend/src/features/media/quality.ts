// features/media/quality.ts —— 从文件名解析版本质量标签（分辨率 / HDR / 编码 / 片源 / 音轨）
// 检测口径与后端 services/dedup/core/quality_scorer.py、scanner 的路径检测一致（UHD 视为 4K、.DV. 视为杜比视界）。
// 后端扫描器不写 hdr_type / audio_format，只体现在评分里，所以界面上的 HDR / 音轨标签由这里从文件名补出来。
// 匹配都要求两侧是非字母数字，避免把片名里的字母组合当成标签（Avatar ≠ AVC）。

export interface QualityTags {
  res: string | null
  hdr: string | null
  codec: string | null
  source: string | null
  audio: string | null
}

// 不用正则后行断言（老 Safari 不支持）：给文本两端补空格，用显式的非字母数字字符当边界
const B = '[^A-Z0-9]'
const re = (body: string) => new RegExp(`${B}(?:${body})${B}`)

const RES: Array<[RegExp, string]> = [
  [re('2160P|4K|UHD'), '4K'],
  [re('1080[PI]'), '1080p'],
  [re('720P'), '720p'],
  [re('480P'), '480p'],
]
const CODEC: Array<[RegExp, string]> = [
  [re('HEVC|X265|H\\.?265'), 'HEVC'],
  [re('AVC|X264|H\\.?264'), 'AVC'],
  [re('AV1'), 'AV1'],
  [re('VP9'), 'VP9'],
]
const SOURCE: Array<[RegExp, string]> = [
  [re('REMUX'), 'REMUX'],
  [re(`BLU${B}?RAY`), 'BluRay'],
  [re(`WEB${B}?DL`), 'WEB-DL'],
  [re(`WEB${B}?RIP`), 'WEBRip'],
  [re('HDTV'), 'HDTV'],
  [re('DVDRIP'), 'DVDRip'],
]

function first(table: Array<[RegExp, string]>, text: string): string | null {
  return table.find(([pattern]) => pattern.test(text))?.[1] ?? null
}

function hdrOf(t: string): string | null {
  if (re('DV|DOVI').test(t) || new RegExp(`DOLBY${B}?VISION`).test(t)) return 'DV'
  if (new RegExp(`${B}HDR10(?:\\+|PLUS)`).test(t)) return 'HDR10+'
  if (new RegExp(`${B}HDR`).test(t)) return 'HDR'
  return null
}

function audioOf(t: string): string | null {
  const atmos = re('ATMOS').test(t)
  const truehd = re('TRUEHD').test(t)
  if (truehd && atmos) return 'TrueHD Atmos'
  if (atmos) return 'Atmos'
  if (truehd) return 'TrueHD'
  if (new RegExp(`${B}DTS${B}?HD${B}?MA${B}`).test(t)) return 'DTS-HD MA'
  if (new RegExp(`${B}DTS${B}?HD${B}`).test(t)) return 'DTS-HD'
  if (new RegExp(`${B}DTS${B}?X${B}`).test(t)) return 'DTS:X'
  if (re('DTS').test(t)) return 'DTS'
  if (re('FLAC').test(t)) return 'FLAC'
  const ddp = t.match(new RegExp(`${B}(?:DDP|DD\\+|EAC3)(\\d\\.\\d)?${B}`))
  if (ddp) return ddp[1] ? `DDP ${ddp[1]}` : 'DDP'
  if (re('AC3').test(t)) return 'AC3'
  if (re('AAC').test(t)) return 'AAC'
  return null
}

const VIDEO_EXT = /\.(mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso|strm)$/i
// 片名之后通常紧跟这些：分辨率 / 片源 / 编码 / HDR / 音轨 / 集号
const STOP_TOKEN =
  /^(?:\d{3,4}[pi]|4k|uhd|remux|blu-?ray|bdrip|web-?dl|webrip|hdtv|dvdrip|hevc|avc|x26[45]|h26[45]|hdr\S*|dv|dovi|atmos|truehd|dts\S*|ddp\S*|aac\S*|ac3|flac|\d{1,2}bit|s\d{1,3}(?:e\d{1,4})?|e\d{1,4})$/i
const YEAR_TOKEN = /^(?:19|20)\d{2}$/

/**
 * 从文件名 / 清洗后的标题里取「片名 + 年份」，作为 TMDB 未命中时的标题兜底。
 * 支持「片名 (年份) - 画质…」和 scene 名「Title.Words.2017.1080p…」；年份取片名之后、画质之前的最后一个年份，
 * 所以「Blade.Runner.2049.2017」→ Blade Runner 2049 / 2017，「1917.2019」→ 1917 / 2019。
 */
export function parseTitleYear(name: string | null | undefined): { title: string; year: number | null } {
  const base = String(name ?? '').split('/').pop()!.replace(VIDEO_EXT, '').replace(/^\[[^\]]*\]\s*/, '').trim()
  const paren = base.match(/^(.+?)\s*[（(]((?:19|20)\d{2})[)）]/)
  if (paren) return { title: paren[1].replace(/[\s.\-–—_]+$/, '').trim(), year: Number(paren[2]) }

  const tokens = base
    .split(/[\s._]+/)
    .map((t) => t.replace(/[[\]]/g, ''))
    .filter((t) => t && !/^[-–—]+$/.test(t))
  let stop = tokens.findIndex((t) => STOP_TOKEN.test(t))
  if (stop < 0) stop = tokens.length
  let yearAt = -1
  for (let i = 1; i < stop; i++) if (YEAR_TOKEN.test(tokens[i])) yearAt = i
  const titleTokens = tokens.slice(0, yearAt > 0 ? yearAt : stop)
  const title = titleTokens.join(' ').replace(/[\s\-–—]+$/, '').trim()
  return { title: title || base, year: yearAt > 0 ? Number(tokens[yearAt]) : null }
}

export function parseQuality(name: string | null | undefined): QualityTags {
  const t = ` ${String(name ?? '').toUpperCase()} `
  return { res: first(RES, t), hdr: hdrOf(t), codec: first(CODEC, t), source: first(SOURCE, t), audio: audioOf(t) }
}
