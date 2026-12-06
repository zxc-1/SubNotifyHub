import { describe, expect, it } from 'vitest'
import * as s from '@/features/strm/strmSettings'
import { makePlaybackConfig, makeStrmConfig, makeUrlParams } from '../../../fixtures/media/strm'

const STRM = makeStrmConfig({ min_file_size_bytes: 200 * 2 ** 20 })
const PLAYBACK = makePlaybackConfig({ max_total_bytes_per_second: 10 * 2 ** 20 })

describe('STRM 默认值', () => {
  it('草稿照配置来：最小文件按字节，没设的输出目录是空字符串', () => {
    expect(s.strmDraftOf(STRM)).toEqual({
      base_url: 'http://10.0.0.2:8000',
      play_mode: 'auto',
      simple_naming: true,
      min_file_size_bytes: 200 * 2 ** 20,
    })
    // 0 是不限，输入框空着
    expect(s.strmDraftOf(makeStrmConfig()).min_file_size_bytes).toBeNull()
  })

  it('只交改过的字段；最小文件空着是 0', () => {
    const draft = s.strmDraftOf(STRM)
    expect(s.strmPatch(STRM, draft)).toEqual({})
    draft.play_mode = 'proxy'
    draft.min_file_size_bytes = null
    draft.base_url = ' http://10.0.0.3:8000 '
    expect(s.strmPatch(STRM, draft)).toEqual({
      play_mode: 'proxy',
      min_file_size_bytes: 0,
      base_url: 'http://10.0.0.3:8000',
    })
  })

  it('校验：播放地址的规则和任务一样，空着提醒（任务会没有默认地址）', () => {
    const errors = (base_url: string) => s.validateStrm({ ...s.strmDraftOf(STRM), base_url })
    expect(errors('http://10.0.0.2:8000')).toEqual({})
    expect(errors('10.0.0.2')).toHaveProperty('base_url')
    expect(errors('http://10.0.0.2/a b').base_url).toBe('地址里不能有空格')
    expect(errors('')).toEqual({})
    expect(s.strmWarnings({ ...s.strmDraftOf(STRM), base_url: '' })).toEqual([
      '没有默认播放地址：新建 STRM 任务时每个都要自己填。',
    ])
  })
})

describe('分享播放和并发', () => {
  it('草稿：带宽按 MiB/s，0 是不限（空着）；输出目录没设是空字符串', () => {
    expect(s.playbackDraftOf(PLAYBACK)).toEqual({
      max_streams: 4,
      bandwidth_mib: 10,
      concurrent_copy_enabled: false,
      share_target_path: '/分享播放',
      share_output_root: '',
      cleanup_enabled: false,
      cleanup_cron: '0 3 * * *',
      copy_retention_days: 7,
    })
    expect(s.playbackDraftOf(makePlaybackConfig()).bandwidth_mib).toBeNull()
  })

  it('只交改过的：带宽换回字节、空着是 0；输出目录空着是 null', () => {
    const base = makePlaybackConfig({ share_output_root: '/strm/share' })
    const draft = s.playbackDraftOf(base)
    expect(s.playbackPatch(base, draft)).toEqual({})
    draft.bandwidth_mib = 2.5
    draft.share_output_root = ''
    draft.share_target_path = ' /网盘/分享 '
    draft.cleanup_enabled = true
    expect(s.playbackPatch(base, draft)).toEqual({
      max_total_bytes_per_second: 2_621_440,
      share_output_root: null,
      share_target_path: '/网盘/分享',
      cleanup_enabled: true,
    })
    // 原来限了速，清空就是不限
    const limited = { ...s.playbackDraftOf(PLAYBACK), bandwidth_mib: null }
    expect(s.playbackPatch(PLAYBACK, limited)).toEqual({ max_total_bytes_per_second: 0 })
  })

  it('校验：并发至少 1 的整数；带宽不能是负数；保留 1–365 天', () => {
    const errors = (over: Partial<s.PlaybackDraft>) =>
      s.validatePlayback({ ...s.playbackDraftOf(PLAYBACK), ...over })
    expect(errors({})).toEqual({})
    expect(errors({ max_streams: 0 }).max_streams).toBe('至少 1 路')
    expect(errors({ max_streams: 1.5 }).max_streams).toBe('要填整数')
    expect(errors({ max_streams: null }).max_streams).toBe('至少 1 路')
    expect(errors({ bandwidth_mib: -1 }).bandwidth).toBe('不能是负数')
    expect(errors({ bandwidth_mib: Number.NaN }).bandwidth).toBe('要填数字')
    expect(errors({ copy_retention_days: 0 }).retention).toBe('要在 1 到 365 天之间')
    expect(errors({ copy_retention_days: 366 }).retention).toBeDefined()
    expect(errors({ copy_retention_days: 2.5 }).retention).toBe('要填整数')
  })

  it('校验：网盘目录照后端（以 / 分段、不含 . 和 ..、不超过 32 层）；输出目录是不含 .. 的绝对路径', () => {
    const errors = (over: Partial<s.PlaybackDraft>) =>
      s.validatePlayback({ ...s.playbackDraftOf(PLAYBACK), ...over })
    expect(errors({ share_target_path: '/分享播放/电影' })).toEqual({})
    // 空着后端用默认的 /分享播放
    expect(errors({ share_target_path: '  ' })).toEqual({})
    expect(errors({ share_target_path: '/a/../b' }).share_target_path).toBeDefined()
    expect(errors({ share_target_path: '/a\\b' }).share_target_path).toBeDefined()
    expect(
      errors({ share_target_path: '/' + Array(33).fill('a').join('/') }).share_target_path,
    ).toBe('最多 32 层目录')
    expect(errors({ share_target_path: `/${'名'.repeat(86)}` }).share_target_path).toBe(
      '每一层的名字太长了',
    )
    expect(errors({ share_output_root: 'strm/share' }).share_output_root).toBe(
      '要写服务器上的绝对路径，以 / 开头',
    )
    expect(errors({ share_output_root: '/strm/../etc' }).share_output_root).toBeDefined()
    expect(errors({ share_output_root: '' })).toEqual({})
  })
})

describe('STRM 链接的参数名', () => {
  const VIEW = makeUrlParams({ parameters: { file_name: 'name' } })

  it('草稿：改过的写名字，没改的空着（用默认的）', () => {
    expect(s.paramsDraftOf(VIEW)).toEqual({
      file_id: '',
      account: '',
      share_code: '',
      password: '',
      file_name: 'name',
      share_id: '',
      target_folder: '',
    })
    expect(s.URL_PARAMS.map((p) => p.key)).toEqual(Object.keys(VIEW.defaults))
  })

  it('提交：只交和默认不一样的；全空是恢复默认（空对象）', () => {
    const draft = s.paramsDraftOf(VIEW)
    expect(s.paramsBody(draft, VIEW.defaults)).toEqual({ file_name: 'name' })
    draft.file_name = 'fileName'
    draft.file_id = ' fid '
    expect(s.paramsBody(draft, VIEW.defaults)).toEqual({ file_id: 'fid' })
    expect(s.paramsChanged(VIEW, draft)).toBe(true)
    expect(s.paramsChanged(VIEW, s.paramsDraftOf(VIEW))).toBe(false)
  })

  it('校验照后端：字母开头、只有字母数字下划线、最多 64 个字；不能重名；不能用授权字段', () => {
    const errors = (over: Partial<s.ParamsDraft>) =>
      s.validateParams({ ...s.paramsDraftOf(VIEW), ...over }, VIEW.defaults)
    expect(errors({})).toEqual({})
    expect(errors({ file_id: '1abc' }).file_id).toBe('字母开头，只能有字母、数字和下划线')
    expect(errors({ file_id: 'a-b' }).file_id).toBeDefined()
    expect(errors({ file_id: 'a'.repeat(65) }).file_id).toBe('最多 64 个字')
    expect(errors({ file_id: 'token' }).file_id).toBe('不能用 token，它是授权字段')
    // 改成另一项的默认名字也算重名
    expect(errors({ file_id: 'account' }).file_id).toBe('和「账号」重名了')
    expect(errors({ share_id: 'sid', target_folder: 'sid' })).toEqual({
      target_folder: '和「分享 ID」重名了',
    })
  })
})

describe('别处改过以后合并草稿', () => {
  it('自己没改的换成新的；自己改了的留着；两边都改了的列出来', () => {
    const before = { a: 1, b: 2, c: 3 }
    const after = { a: 10, b: 20, c: 3 }
    const draft = { a: 1, b: 5, c: 7 }
    expect(s.rebase(before, after, draft)).toEqual({
      draft: { a: 10, b: 5, c: 7 },
      clashes: ['b'],
    })
    // 两边改成一样的不算冲突
    expect(s.rebase({ a: 1 }, { a: 5 }, { a: 5 }).clashes).toEqual([])
  })
})

describe('后端报的字段', () => {
  it('配置路径对到表单的格子', () => {
    expect(s.settingsField('strm.base_url')).toBe('base_url')
    expect(s.settingsField('strm.min_file_size_bytes')).toBe('min_file_size_bytes')
    expect(s.settingsField('playback.max_total_bytes_per_second')).toBe('bandwidth')
    expect(s.settingsField('playback.copy_retention_days')).toBe('retention')
    expect(s.settingsField('playback.share_target_path')).toBe('share_target_path')
    expect(s.settingsField('playback.cleanup_cron')).toBe('cleanup_cron')
    expect(s.settingsField('search.tg')).toBeNull()
  })
})
