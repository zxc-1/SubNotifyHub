import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import type { ConfigView, MediaConfig } from '@/types/media'
import { makeConfigView, makeSubscriptionDefaults } from '../../../fixtures/media/settings'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'

let seq = 0
const system = {
  config: vi.fn(),
  send: vi.fn(),
  configIntent: vi.fn((revision: number, patch: Record<string, unknown>, description: string) =>
    reactive({
      key: `key_${++seq}`,
      method: 'PATCH',
      path: '/api/media/config',
      body: { expected_revision: revision, patch },
      description,
      sensitive: false,
      createdAt: 0,
      state: 'idle',
    }),
  ),
}
vi.mock('@/api/media/system', () => ({ useMediaSystemApi: () => system, MEDIA_API: '/api/media' }))
const dirs = {
  cloudAccounts: vi.fn(),
  send: vi.fn(),
  accountIntent: vi.fn(
    (bindingId: string, revision: number, changes: Record<string, unknown>, description: string) =>
      reactive({
        key: `account_${++seq}`,
        method: 'PATCH',
        path: `/api/media/cloud-accounts/${bindingId}`,
        body: { expected_revision: revision, ...changes },
        description,
        sensitive: false,
        createdAt: 0,
        state: 'idle',
      }),
  ),
}
vi.mock('@/api/media/directories', async () => {
  const actual =
    await vi.importActual<typeof import('@/api/media/directories')>('@/api/media/directories')
  return { ...actual, useMediaDirectoriesApi: () => dirs }
})
const subsApi = { videoExtensions: vi.fn() }
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => subsApi }))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))

const { default: SettingsForm } =
  await import('@/features/subscriptions/settings/components/SettingsForm.vue')

// 目录选择器自己读接口，另有单测；这里只看选了以后怎么提交
const DirPicker = {
  props: ['accounts', 'modelValue', 'disabled'],
  emits: ['update:modelValue'],
  template: `<div data-test="dir-picker">
    <span data-test="dir-value">{{ modelValue ? modelValue.binding_id + ':' + modelValue.root_id : '未选择' }}</span>
    <button type="button" data-test="pick-quark" :disabled="disabled"
      @click="$emit('update:modelValue', { binding_id: 'binding_quark', root_id: '0' })" />
    <button type="button" data-test="pick-999" :disabled="disabled"
      @click="$emit('update:modelValue', { binding_id: accounts[0].binding_id, root_id: '999' })" />
  </div>`,
}

const SOURCES = [
  { id: 'pansou', available: true, reason: null },
  { id: 're0', available: true, reason: null },
  { id: 'crawler', available: false, reason: 'SOURCE_DISABLED' },
]
const ACCOUNTS = [
  makeCloudAccount(),
  makeCloudAccount({
    binding_id: 'binding_quark',
    provider_id: 'quark',
    name: '夸克',
    default_root_id: '0',
    is_default: false,
  }),
]

function view(revision: number, overrides: Partial<MediaConfig> = {}): ConfigView {
  return makeConfigView(revision, overrides)
}

// 假后端：PATCH /config 按后端 _merge 的规则合进当前配置（字典逐键合并，列表和按账号的两张表整个替换）
let server: ConfigView
type Json = Record<string, unknown>
const isDict = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v)
function merge(current: Json, patch: Json, path = ''): Json {
  const out = { ...current }
  for (const [key, value] of Object.entries(patch)) {
    const whole = path === 'subscription_defaults.cleanup' && key.endsWith('accounts')
    out[key] =
      !whole && isDict(value) && isDict(current[key])
        ? merge(current[key] as Json, value, path ? `${path}.${key}` : key)
        : value
  }
  return out
}
async function applyPatch(intent: WriteIntent): Promise<ConfigView> {
  const { patch } = intent.body as { patch: Json }
  server = {
    ...server,
    revision: server.revision + 1,
    values: merge(server.values as unknown as Json, patch) as unknown as MediaConfig,
  }
  return server
}
function defaultsView(revision: number, overrides: Parameters<typeof makeSubscriptionDefaults>[0]) {
  return view(revision, { subscription_defaults: makeSubscriptionDefaults(overrides) })
}

let wrapper: VueWrapper | null = null
async function mountForm(props: Record<string, unknown> = {}) {
  wrapper = mount(SettingsForm, {
    props: { sources: SOURCES, providers: ['pan115', 'quark'], ...props },
    attachTo: document.body,
    global: { stubs: { CloudDirPicker: DirPicker } },
  })
  await flushPromises()
  return wrapper
}
const sentPatches = () =>
  system.configIntent.mock.calls.map(([revision, patch]) => ({ revision, patch }))
const lastPatch = () => sentPatches().at(-1)?.patch
const section = (w: VueWrapper, id: string) => w.find(`[data-section="${id}"]`)
const saveButton = (w: VueWrapper) => w.find<HTMLButtonElement>('[data-test="settings-save"]')

async function save(w: VueWrapper) {
  await saveButton(w).trigger('click')
  await flushPromises()
}

const conflict = () =>
  new ApiError('配置版本已变化', 409, 'REVISION_CONFLICT', { current_revision: 8 })

describe('订阅设置表单', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    system.config.mockReset()
    system.send.mockReset()
    server = view(7)
    system.config.mockImplementation(async () => server)
    system.send.mockImplementation(applyPatch)
    dirs.cloudAccounts.mockResolvedValue(ACCOUNTS)
    subsApi.videoExtensions.mockResolvedValue(['.mkv', '.mp4', '.ts'])
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('读到以后按分区显示；只提交改过的字段，保存后以服务端为准', async () => {
    const w = await mountForm()
    expect(w.findAll('[data-section]').map((s) => s.attributes('data-section'))).toEqual([
      'target',
      'schedule',
      'search',
      'files',
      'quality',
      'space',
      'organize',
      'cleanup',
    ])
    expect(w.findAll('.ss-index [data-jump]').map((b) => b.attributes('data-jump'))).toEqual([
      'target',
      'schedule',
      'search',
      'files',
      'quality',
      'space',
      'organize',
      'cleanup',
    ])
    expect(saveButton(w).element.disabled).toBe(true)
    expect(w.find('[data-test="settings-dirty"]').text()).toBe('没有改动')

    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await w.find('[data-season-format="chinese_season"]').trigger('click')
    expect(w.find('[data-season-format="chinese_season"]').attributes('aria-checked')).toBe('true')
    expect(w.find('[data-test="settings-dirty"]').text()).toBe('改了 2 项')
    expect(w.find('.ss-index [data-jump="schedule"]').classes()).toContain('is-dirty')
    expect(w.find('.ss-index [data-jump="organize"]').classes()).toContain('is-dirty')
    expect(w.find('.ss-index [data-jump="search"]').classes()).not.toContain('is-dirty')

    await save(w)
    expect(sentPatches()).toEqual([
      {
        revision: 7,
        patch: { cron: '0 3 * * *', organization: { season_directory_format: 'chinese_season' } },
      },
    ])
    expect(system.configIntent.mock.calls[0][2]).toBe('保存订阅设置')
    expect(toast.success).toHaveBeenCalledWith('订阅设置已保存')
    expect(w.find('[data-test="settings-dirty"]').text()).toBe('没有改动')
    expect(saveButton(w).element.disabled).toBe(true)
  })

  it('默认目标：换了目录账号和目录一起提交；「不设默认」提交 null', async () => {
    const w = await mountForm()
    expect(w.find('[data-test="dir-value"]').text()).toBe('binding_115:2345')
    await w.find('[data-test="pick-quark"]').trigger('click')
    await save(w)
    expect(lastPatch()).toEqual({
      subscription_defaults: { target: { binding_id: 'binding_quark', root_id: '0' } },
    })

    await w.find('[data-test="clear-target"]').trigger('click')
    expect(w.find('[data-test="no-target"]').exists()).toBe(true)
    await save(w)
    expect(lastPatch()).toEqual({ subscription_defaults: { target: null } })
  })

  it('每个账号的默认目录：选了马上保存，不算进保存条；账号被别处改过时重读账号', async () => {
    dirs.send.mockResolvedValueOnce({ ...ACCOUNTS[1], default_root_id: '999', revision: 3 })
    const w = await mountForm()
    const quark = section(w, 'target').find('[data-account-dir="binding_quark"]')
    expect(quark.find('[data-test="dir-value"]').text()).toBe('binding_quark:0')
    await quark.find('[data-test="pick-999"]').trigger('click')
    await flushPromises()
    expect(dirs.accountIntent).toHaveBeenCalledWith(
      'binding_quark',
      2,
      { default_root_id: '999' },
      '改「夸克 · 夸克」的默认目录',
    )
    expect(quark.find('[data-test="dir-value"]').text()).toBe('binding_quark:999')
    expect(w.find('[data-test="settings-dirty"]').text()).toBe('没有改动')

    dirs.send.mockRejectedValueOnce(new ApiError('账号版本已变化', 409, 'REVISION_CONFLICT', {}))
    dirs.cloudAccounts.mockResolvedValueOnce([ACCOUNTS[0], { ...ACCOUNTS[1], revision: 9 }])
    await section(w, 'target')
      .find('[data-account-dir="binding_115"] [data-test="pick-999"]')
      .trigger('click')
    await flushPromises()
    expect(dirs.cloudAccounts).toHaveBeenCalledTimes(2)
    expect(quark.find('[data-test="dir-value"]').text()).toBe('binding_quark:0')
  })

  it('搜索来源选自定义：列出能力表的来源，按排好的顺序提交开着的', async () => {
    const w = await mountForm()
    const search = section(w, 'search')
    expect(search.find('[data-sources="global"]').attributes('aria-checked')).toBe('true')
    expect(search.find('[data-item]').exists()).toBe(false)
    await search.find('[data-sources="custom"]').trigger('click')
    expect(search.findAll('[data-item]').map((i) => i.attributes('data-item'))).toEqual([
      'pansou',
      're0',
      'crawler',
    ])
    expect(search.find('[data-item="crawler"]').text()).toContain('全局停用：来源已关闭')
    await search.find('[data-item="re0"] [data-move="up"]').trigger('click')
    expect(search.findAll('[data-item]').map((i) => i.attributes('data-item'))).toEqual([
      're0',
      'pansou',
      'crawler',
    ])
    await save(w)
    expect(lastPatch()).toEqual({ subscription_defaults: { search_sources: ['re0', 'pansou'] } })
  })

  it('「不搜索」提交空表，「按全局」提交 null；自定义里一个都没开时写明等于不搜索', async () => {
    server = defaultsView(7, { search_sources: ['pansou'] })
    const w = await mountForm()
    const search = section(w, 'search')
    expect(search.find('[data-sources="custom"]').attributes('aria-checked')).toBe('true')
    await search.find('[data-item="pansou"] input[type="checkbox"]').setValue(false)
    expect(search.find('[data-sources="custom"]').attributes('aria-checked')).toBe('true')
    expect(search.find('[data-test="sources-empty"]').exists()).toBe(true)

    await search.find('[data-sources="off"]').trigger('click')
    expect(search.find('[data-test="no-search"]').exists()).toBe(true)
    await save(w)
    expect(lastPatch()).toEqual({ subscription_defaults: { search_sources: [] } })

    await search.find('[data-sources="global"]').trigger('click')
    await save(w)
    expect(lastPatch()).toEqual({ subscription_defaults: { search_sources: null } })
  })

  it('关键词、验链、秒传：验链空着按全局（占位写出全局的值），间隔可以填 0.5；开秒传后选收哪些网盘', async () => {
    const w = await mountForm()
    const search = section(w, 'search')
    expect(search.find('[data-field="max_attempted"]').attributes('placeholder')).toBe(
      '按全局（20）',
    )
    expect(search.find('[data-field="interval_seconds"]').attributes('placeholder')).toBe(
      '按全局（1）',
    )
    await search.find('[data-field="keywords"]').setValue('Breaking Bad, 绝命毒师')
    await search.find('[data-field="interval_seconds"]').setValue('0.5')
    expect(search.find('[data-provider]').exists()).toBe(false)
    await search.find('[data-field="enable_rapid"]').setValue(true)
    expect(search.findAll('[data-provider]').map((b) => b.attributes('aria-pressed'))).toEqual([
      'true',
      'true',
    ])
    await search.find('[data-provider="quark"]').trigger('click')
    // 最后一个开着的不能关：一个都不选，后端当成全部
    expect(search.find<HTMLButtonElement>('[data-provider="pan115"]').element.disabled).toBe(true)
    await save(w)
    expect(lastPatch()).toEqual({
      subscription_defaults: {
        search_keywords: ['Breaking Bad', '绝命毒师'],
        validation_budget: { interval_seconds: 0.5 },
        enable_rapid: true,
        source_providers: ['pan115'],
      },
    })
  })

  it('填错了写在那一块、目录和保存条上标出来，不能保存；点保存条上的分区名跳过去', async () => {
    const w = await mountForm()
    await section(w, 'search').find('[data-field="max_attempted"]').setValue('0')
    expect(section(w, 'search').find('[data-test="section-error"]').text()).toContain(
      '验链次数要填正整数',
    )
    expect(w.find('.ss-index [data-jump="search"]').classes()).toContain('is-error')
    expect(saveButton(w).element.disabled).toBe(true)
    const link = w.find('[data-test="settings-errors"] [data-jump="search"]')
    expect(link.text()).toBe('搜索')
    await link.trigger('click')
    expect(document.activeElement?.getAttribute('data-section')).toBe('search')
  })

  it('质量：改分辨率下限；换更好版本的两个开关和按账号的选择', async () => {
    const w = await mountForm()
    const quality = section(w, 'quality')
    await quality.find('select[data-field="min_resolution"]').setValue('2160p')
    await quality.find('[data-field="upgrade_cloud"]').setValue(true)
    const quark = quality.find('[data-test="upgrade-accounts"] [data-account="binding_quark"]')
    expect(quark.find('[data-choice="inherit"]').attributes('title')).toBe(
      '跟随全局：换，删旧的网盘文件',
    )
    await quark.find('[data-choice="off"]').trigger('click')
    await save(w)
    expect(lastPatch()).toEqual({
      subscription_defaults: {
        quality: { min_resolution: '2160p' },
        cleanup: { upgrade_cloud: true, upgrade_accounts: { binding_quark: false } },
      },
    })
  })

  it('文件格式和剩余空间', async () => {
    const w = await mountForm()
    await section(w, 'files').find('[data-ext=".ts"]').trigger('click')
    await section(w, 'space').find('[data-field="space_enabled"]').setValue(true)
    await section(w, 'space').find('input[aria-label="最小剩余空间"]').setValue('50')
    await save(w)
    expect(lastPatch()).toEqual({
      subscription_defaults: {
        file_filter: { extensions: ['.mkv', '.mp4'] },
        space_guard: { enabled: true, min_free_bytes: 50 * 2 ** 30 },
      },
    })
  })

  it('清理：所有账号一样时不列账号；按账号时每个账号一行，整个字典提交；自动归档的天数', async () => {
    const w = await mountForm()
    const cleanup = section(w, 'cleanup')
    expect(cleanup.find('[data-test="cleanup-accounts"]').exists()).toBe(false)
    await cleanup.find('[data-cleanup-mode="per_account"]').trigger('click')
    const accounts = cleanup.find('[data-test="cleanup-accounts"]')
    expect(accounts.findAll('[data-account]').length).toBe(2)
    const inherit = () =>
      accounts.find('[data-account="binding_quark"] [data-choice="inherit"]').attributes('title')
    expect(inherit()).toBe('跟随全局：都留着')
    await accounts.find('[data-account="binding_115"] [data-choice="on"]').trigger('click')
    await cleanup.find('[data-field="archive_strm"]').setValue(true)
    expect(inherit()).toBe('跟随全局：留网盘文件、删 STRM')
    await cleanup.find('[data-field="inactive_days"]').setValue('30')
    await save(w)
    expect(lastPatch()).toEqual({
      subscription_defaults: {
        cleanup: {
          mode: 'per_account',
          accounts: { binding_115: true },
          archive_strm: true,
          inactive_days: 30,
        },
      },
    })
  })

  it('保存后的提醒逐条写在「搜索」里，下次保存成功就清掉', async () => {
    system.send.mockResolvedValueOnce({
      ...view(8, { cron: '0 3 * * *' }),
      warnings: [
        { source: 'tg_private', code: 'SEARCH_CHANNEL_UNAVAILABLE' },
        { source: '#3', code: 'SEARCH_SOURCE_UNSUPPORTED' },
      ],
    })
    system.send.mockResolvedValueOnce(view(9, { cron: '0 20 * * *' }))
    const w = await mountForm()
    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await save(w)
    expect(toast.warn).toHaveBeenCalledWith('订阅设置已保存，有 2 条提醒，见「搜索」')
    expect(
      section(w, 'search')
        .findAll('[data-test="save-warnings"] li')
        .map((li) => li.text()),
    ).toEqual(['TG 私有频道：频道没配好，跳过了', '第 3 个来源：不支持这个来源，跳过了'])

    await section(w, 'schedule').find('select').setValue('0 20 * * *')
    await save(w)
    expect(w.find('[data-test="save-warnings"]').exists()).toBe(false)
  })

  it('版本冲突但服务端没动这些字段：换新版本自动重提一次', async () => {
    system.send.mockRejectedValueOnce(conflict())
    system.send.mockResolvedValueOnce(view(9, { cron: '0 3 * * *', timezone: 'UTC' }))
    system.config.mockResolvedValueOnce(view(7)).mockResolvedValueOnce(view(8, { timezone: 'UTC' }))
    const w = await mountForm()
    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await save(w)
    expect(sentPatches()).toEqual([
      { revision: 7, patch: { cron: '0 3 * * *' } },
      { revision: 8, patch: { cron: '0 3 * * *' } },
    ])
    const [first, second] = system.send.mock.calls.map(([intent]) => (intent as WriteIntent).key)
    expect(second).not.toBe(first)
    expect(w.find('.m-conflict').exists()).toBe(false)
  })

  it('服务端也改了同一字段：显示冲突、保留草稿，选「覆盖」按新版本提交', async () => {
    system.send.mockRejectedValueOnce(conflict())
    system.send.mockResolvedValueOnce(view(9, { cron: '0 3 * * *' }))
    system.config
      .mockResolvedValueOnce(view(7))
      .mockResolvedValueOnce(view(8, { cron: '0 */12 * * *' }))
    const w = await mountForm()
    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await save(w)
    expect(w.find('.m-conflict').text()).toContain('默认定时')
    expect(section(w, 'schedule').find<HTMLSelectElement>('select').element.value).toBe('0 3 * * *')
    await w.find('button[data-action="overwrite"]').trigger('click')
    await flushPromises()
    expect(sentPatches()[1]).toEqual({ revision: 8, patch: { cron: '0 3 * * *' } })
  })

  it('选「重新读取」就放弃草稿，用服务端的新值', async () => {
    system.send.mockRejectedValueOnce(conflict())
    system.config
      .mockResolvedValueOnce(view(7))
      .mockResolvedValueOnce(view(8, { cron: '0 */12 * * *' }))
    const w = await mountForm()
    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await save(w)
    await w.find('button[data-action="reload"]').trigger('click')
    await flushPromises()
    expect(section(w, 'schedule').find<HTMLSelectElement>('select').element.value).toBe(
      '0 */12 * * *',
    )
    expect(w.find('.m-conflict').exists()).toBe(false)
    expect(w.find('[data-test="settings-dirty"]').text()).toBe('没有改动')
  })

  it('没收到结果时提示，「再试」发同一个请求', async () => {
    system.send.mockImplementationOnce(async (intent: WriteIntent) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent, new Error('timeout'))
    })
    system.send.mockResolvedValueOnce(view(8, { cron: '0 3 * * *' }))
    const w = await mountForm()
    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await save(w)
    expect(w.find('.m-unknown-outcome').text()).toContain('保存订阅设置')
    await w.find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    const [first, second] = system.send.mock.calls.map(([intent]) => intent)
    expect(second).toBe(first)
    expect(system.configIntent).toHaveBeenCalledTimes(1)
  })

  it('没收到结果后直接再点保存：内容没变还是同一个请求', async () => {
    system.send.mockImplementationOnce(async (intent: WriteIntent) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent, new Error('timeout'))
    })
    const w = await mountForm()
    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await save(w)
    await save(w)
    const [first, second] = system.send.mock.calls.map(([intent]) => (intent as WriteIntent).key)
    expect(second).toBe(first)
  })

  it('后端 422 的字段对到分区显示，改了草稿就不再显示', async () => {
    system.send.mockRejectedValueOnce(
      new ApiError('媒体配置校验失败', 422, 'VALIDATION_ERROR', {
        fields: [
          { loc: ['subscription_defaults', 'cleanup', 'inactive_days'], type: 'less_than_equal' },
        ],
      }),
    )
    const w = await mountForm()
    await section(w, 'cleanup').find('[data-field="inactive_days"]').setValue('30')
    await save(w)
    expect(section(w, 'cleanup').find('[data-test="section-error"]').text()).toBe(
      '多久没新文件自动归档：超过上限',
    )
    expect(w.find('.ss-index [data-jump="cleanup"]').classes()).toContain('is-error')
    // 后端的错不挡保存：改了再提交就行
    expect(saveButton(w).element.disabled).toBe(false)
    await section(w, 'cleanup').find('[data-field="inactive_days"]').setValue('31')
    expect(section(w, 'cleanup').find('[data-test="section-error"]').exists()).toBe(false)
  })

  it('撤销修改回到读到的；恢复默认先确认、只改草稿，点保存才提交', async () => {
    const w = await mountForm()
    await section(w, 'schedule').find('select').setValue('0 3 * * *')
    await w.find('[data-test="settings-discard"]').trigger('click')
    expect(section(w, 'schedule').find<HTMLSelectElement>('select').element.value).toBe(
      '0 */6 * * *',
    )
    expect(w.find('[data-test="settings-dirty"]').text()).toBe('没有改动')

    confirm.mockResolvedValueOnce(false)
    await w.find('[data-test="settings-restore"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="settings-dirty"]').text()).toBe('没有改动')

    confirm.mockResolvedValueOnce(true)
    await w.find('[data-test="settings-restore"]').trigger('click')
    await flushPromises()
    expect(confirm.mock.calls[1][0].message).toContain('点「保存」才生效')
    expect(system.configIntent).not.toHaveBeenCalled()
    // 夹具里有默认目录和 1080p 下限：恢复默认就是去掉它们
    await save(w)
    expect(lastPatch()).toEqual({
      subscription_defaults: { target: null, quality: { min_resolution: null } },
    })
  })

  it('只读时控件都不能点，没有保存条', async () => {
    const w = await mountForm({ readOnly: true })
    expect(w.find('[data-test="settings-save"]').exists()).toBe(false)
    expect(section(w, 'schedule').find<HTMLSelectElement>('select').element.disabled).toBe(true)
    expect(
      w.find<HTMLButtonElement>('[data-season-format="chinese_season"]').element.disabled,
    ).toBe(true)
    expect(
      section(w, 'search').find<HTMLButtonElement>('[data-sources="custom"]').element.disabled,
    ).toBe(true)
    expect(
      section(w, 'cleanup').find<HTMLInputElement>('[data-field="archive_cloud"]').element.disabled,
    ).toBe(true)
  })

  it('读不到配置时说明原因，点重试再读', async () => {
    system.config.mockRejectedValueOnce(new ApiError('后端不可用', 503, 'MEDIA_BACKEND_NOT_READY'))
    const w = await mountForm()
    expect(w.find('[data-test="settings-load-error"]').text()).toContain('订阅设置没读到')
    expect(w.find('[data-section]').exists()).toBe(false)
    await w.find('[data-test="settings-load-error"] button').trigger('click')
    await flushPromises()
    expect(w.findAll('[data-section]').length).toBe(8)
  })
})
