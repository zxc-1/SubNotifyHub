import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import type { ConfigView, MediaConfig } from '@/types/media'
import {
  makePlaybackConfig,
  makeStrmConfig,
  makeStrmConfigView,
  makeUrlParams,
} from '../../../fixtures/media/strm'

const { strmIntents } =
  await vi.importActual<typeof import('@/features/strm/api')>('@/features/strm/api')
const { mediaSystemApi } =
  await vi.importActual<typeof import('@/api/media/system')>('@/api/media/system')
// 两边的 send 是同一个假函数，按路径区分
const send = vi.fn()
const api = { ...strmIntents, urlParams: vi.fn(), send }
vi.mock('@/features/strm/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/strm/api')>()),
  useStrmApi: () => api,
}))
const realSystem = mediaSystemApi({} as never)
const system = { config: vi.fn(), configIntent: realSystem.configIntent, send }
vi.mock('@/api/media/system', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/system')>()),
  useMediaSystemApi: () => system,
}))
const forgetPending = vi.fn()
vi.mock('@/api/media/request', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/request')>()),
  forgetPending: (key: string) => forgetPending(key),
}))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: StrmSettings } = await import('@/features/strm/components/StrmSettings.vue')

const view = (revision: number, overrides: Partial<MediaConfig> = {}): ConfigView =>
  makeStrmConfigView(revision, overrides)
const PARAMS = makeUrlParams({ revision: 9, parameters: { file_name: 'name' } })

let wrapper: VueWrapper | null = null
async function mountIt() {
  wrapper = mount(StrmSettings)
  await flushPromises()
  return wrapper
}
const card = (w: VueWrapper, section: string) => w.find(`[data-section="${section}"]`)
const input = (w: VueWrapper, section: string, field: string) =>
  card(w, section).find<HTMLInputElement>(`[data-field="${field}"]`)
const param = (w: VueWrapper, key: string) =>
  card(w, 'params').find<HTMLInputElement>(`[data-param="${key}"] input`)
const sent = () => send.mock.calls.map(([i]) => [i.method, i.path, i.body])
async function submit(w: VueWrapper, section: string) {
  await card(w, section).trigger('submit')
  await flushPromises()
}

describe('STRM 设置', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    for (const fn of [system.config, api.urlParams, send]) fn.mockReset()
    system.config.mockResolvedValue(view(9))
    api.urlParams.mockResolvedValue(PARAMS)
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('三块照配置填好；没改时保存点不了', async () => {
    const w = await mountIt()
    expect(input(w, 'strm', 'base_url').element.value).toBe('http://10.0.0.2:8000')
    expect(card(w, 'strm').find<HTMLInputElement>('[data-play-mode="auto"]').element.checked).toBe(
      true,
    )
    expect(input(w, 'strm', 'simple_naming').element.checked).toBe(true)
    expect(input(w, 'playback', 'max_streams').element.value).toBe('4')
    expect(input(w, 'playback', 'share_target_path').element.value).toBe('/分享播放')
    expect(input(w, 'playback', 'retention').element.value).toBe('7')
    expect(param(w, 'file_id').attributes('placeholder')).toBe('fileId')
    expect(param(w, 'file_name').element.value).toBe('name')
    for (const section of ['strm', 'params', 'playback']) {
      const button = card(w, section).find(`[data-action="save-${section}"]`)
      expect(button.text()).toBe('没有改动')
      expect(button.attributes('disabled')).toBeDefined()
      // 回车提交也不发空的修改
      await submit(w, section)
    }
    expect(send).not.toHaveBeenCalled()
  })

  it('STRM 默认值只交改过的字段；存好后版本号给别的块用', async () => {
    const saved = view(10, {
      strm: makeStrmConfig({ base_url: 'http://10.0.0.3:8000', play_mode: 'proxy' }),
    })
    send
      .mockResolvedValueOnce(saved)
      .mockResolvedValueOnce({
        ...PARAMS,
        revision: 11,
        parameters: { file_name: 'name', file_id: 'fid' },
      })
      .mockResolvedValueOnce(view(12))
    const w = await mountIt()
    // 首尾的空格去掉再交，存好后输入框按保存的结果显示
    await input(w, 'strm', 'base_url').setValue(' http://10.0.0.3:8000 ')
    await card(w, 'strm').find('[data-play-mode="proxy"]').setValue(true)
    await submit(w, 'strm')
    expect(sent()).toEqual([
      [
        'PATCH',
        '/api/media/config',
        {
          expected_revision: 9,
          patch: { strm: { base_url: 'http://10.0.0.3:8000', play_mode: 'proxy' } },
        },
      ],
    ])
    expect(toast.success).toHaveBeenCalledWith(
      '已保存 STRM 默认值：新建的映射用新的，已有的保留自己的',
    )
    expect(card(w, 'strm').find('[data-action="save-strm"]').text()).toBe('没有改动')
    expect(input(w, 'strm', 'base_url').element.value).toBe('http://10.0.0.3:8000')
    await param(w, 'file_id').setValue('fid')
    await submit(w, 'params')
    expect(sent()[1]).toEqual([
      'PUT',
      '/api/media/config-tools/strm-url-params',
      { expected_revision: 10, parameters: { file_name: 'name', file_id: 'fid' } },
    ])
    // 参数名存好后是 11，再存别的块用 11
    await input(w, 'playback', 'max_streams').setValue('8')
    await submit(w, 'playback')
    expect(sent()[2]).toEqual([
      'PATCH',
      '/api/media/config',
      { expected_revision: 11, patch: { playback: { max_streams: 8 } } },
    ])
  })

  it('点保存前不报错；填错了写在格子旁，不提交', async () => {
    const w = await mountIt()
    await input(w, 'strm', 'base_url').setValue('10.0.0.2')
    expect(card(w, 'strm').find('.sst-error').exists()).toBe(false)
    await submit(w, 'strm')
    expect(send).not.toHaveBeenCalled()
    expect(card(w, 'strm').text()).toContain('要写成 http:// 或 https:// 开头的地址')
    await input(w, 'playback', 'retention').setValue('400')
    await submit(w, 'playback')
    expect(card(w, 'playback').text()).toContain('要在 1 到 365 天之间')
    await param(w, 'file_id').setValue('account')
    await submit(w, 'params')
    expect(card(w, 'params').text()).toContain('和「账号」重名了')
    expect(send).not.toHaveBeenCalled()
  })

  it('没有默认播放地址时提醒（不拦保存）', async () => {
    system.config.mockResolvedValueOnce(view(9, { strm: makeStrmConfig({ base_url: '' }) }))
    const w = await mountIt()
    expect(w.find('[data-test="strm-warning"]').text()).toContain('每个都要自己填')
  })

  it('分享播放：带宽 MiB/s 换成字节，输出目录空着交 null；开了定时清理才填时间', async () => {
    system.config.mockResolvedValueOnce(
      view(9, { playback: makePlaybackConfig({ share_output_root: '/strm/share' }) }),
    )
    send.mockResolvedValueOnce(view(10))
    const w = await mountIt()
    expect(card(w, 'playback').text()).not.toContain('清理时间')
    await input(w, 'playback', 'bandwidth').setValue('2.5')
    await input(w, 'playback', 'share_output_root').setValue('')
    await input(w, 'playback', 'cleanup_enabled').setValue(true)
    expect(card(w, 'playback').text()).toContain('清理时间')
    await submit(w, 'playback')
    expect(sent()).toEqual([
      [
        'PATCH',
        '/api/media/config',
        {
          expected_revision: 9,
          patch: {
            playback: {
              max_total_bytes_per_second: 2_621_440,
              share_output_root: null,
              cleanup_enabled: true,
            },
          },
        },
      ],
    ])
  })

  it('参数名「全部用默认」：交空对象', async () => {
    send.mockResolvedValueOnce({ ...PARAMS, revision: 10, parameters: {} })
    const w = await mountIt()
    await card(w, 'params').find('[data-action="reset-params"]').trigger('click')
    await submit(w, 'params')
    expect(sent()).toEqual([
      ['PUT', '/api/media/config-tools/strm-url-params', { expected_revision: 9, parameters: {} }],
    ])
    expect(param(w, 'file_name').element.value).toBe('')
  })

  it('版本冲突：重读，自己没改的换成新的、改了的留着；两边都改了的写出来；再存用新版本', async () => {
    const w = await mountIt()
    await input(w, 'strm', 'base_url').setValue('http://10.0.0.3:8000')
    // 别处把播放方式改成 302、播放地址也改了
    system.config.mockResolvedValueOnce(
      view(12, {
        strm: makeStrmConfig({ base_url: 'http://10.0.0.9:8000', play_mode: 'redirect' }),
      }),
    )
    api.urlParams.mockResolvedValueOnce({ ...PARAMS, revision: 12 })
    send.mockRejectedValueOnce(new ApiError('配置版本已变化', 409, 'REVISION_CONFLICT', {}))
    await submit(w, 'strm')
    const message = card(w, 'strm').find('[data-test="strm-message"]').text()
    expect(message).toContain('刚被别处改过')
    expect(message).toContain('默认播放地址')
    expect(input(w, 'strm', 'base_url').element.value).toBe('http://10.0.0.3:8000')
    expect(
      card(w, 'strm').find<HTMLInputElement>('[data-play-mode="redirect"]').element.checked,
    ).toBe(true)
    send.mockResolvedValueOnce(
      view(13, {
        strm: makeStrmConfig({ base_url: 'http://10.0.0.3:8000', play_mode: 'redirect' }),
      }),
    )
    await submit(w, 'strm')
    expect(sent()[1]).toEqual([
      'PATCH',
      '/api/media/config',
      { expected_revision: 12, patch: { strm: { base_url: 'http://10.0.0.3:8000' } } },
    ])
    // 存成了：说明去掉
    expect(card(w, 'strm').find('[data-test="strm-message"]').exists()).toBe(false)
  })

  it('后端 422 的字段写在格子旁；没收到结果时顶部可以再试', async () => {
    send.mockRejectedValueOnce(
      new ApiError('媒体配置校验失败', 422, 'VALIDATION_ERROR', {
        fields: [{ loc: ['playback', 'share_target_path'], type: 'value_error' }],
      }),
    )
    const w = await mountIt()
    await input(w, 'playback', 'share_target_path').setValue('/x')
    await submit(w, 'playback')
    expect(card(w, 'playback').find('[data-test="playback-message"]').text()).toBe(
      '有几项填得不对，看标红的地方',
    )
    expect(input(w, 'playback', 'share_target_path').attributes('aria-invalid')).toBe('true')
    send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent as never, new Error('timeout'))
    })
    await submit(w, 'playback')
    expect(w.find('.m-unknown-outcome').text()).toContain('保存分享播放和并发设置')
    send.mockResolvedValueOnce(
      view(10, { playback: makePlaybackConfig({ share_target_path: '/x' }) }),
    )
    await w.find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    expect(send.mock.calls[2][0]).toBe(send.mock.calls[1][0])
    expect(toast.success).toHaveBeenCalledWith('已保存分享播放和并发的设置')
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('读失败可以重试', async () => {
    system.config.mockRejectedValueOnce(new ApiError('boom', 500, 'INTERNAL_ERROR', {}))
    const w = await mountIt()
    expect(w.find('[data-test="load-error"]').exists()).toBe(true)
    await w.find('[data-test="load-error"] button').trigger('click')
    await flushPromises()
    expect(card(w, 'strm').exists()).toBe(true)
  })
})
