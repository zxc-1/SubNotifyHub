import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, toRefs } from 'vue'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { makeLegacyRules, makeReference } from '../../../fixtures/media/organization'

const caps = reactive({
  status: 'available' as 'available' | 'unavailable' | 'loading',
  available: true,
  subscriptionBackend: 'native' as 'native' | 'mediahelp' | null,
})
const organization = reactive({ available: true, reason: null as string | null })
const useFakeCaps = defineStore('caps-smart-dirs-page-test', () => ({
  ...toRefs(caps),
  load: vi.fn().mockResolvedValue(undefined),
  refresh: vi.fn().mockResolvedValue(undefined),
  feature: (name: string) =>
    name === 'organization'
      ? { ...organization, actions: [] }
      : { available: true, reason: null, actions: [] },
}))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

let seq = 0
const intent = (method: string, path: string, body: unknown, description: string) => ({
  key: `k${++seq}`,
  method,
  path,
  body,
  description,
  sensitive: false,
  createdAt: 0,
  state: 'idle',
})
const api = {
  reference: vi.fn(),
  dictionary: vi.fn(),
  legacyRules: vi.fn(),
  nativeRules: vi.fn(),
  exportDocument: vi.fn(),
  send: vi.fn(),
  saveLegacyRulesIntent: vi.fn((revision: number, map: unknown, description: string) =>
    intent(
      'PUT',
      '/legacy-rules',
      { expected_revision: revision, tmdbDirectoryConfig: map },
      description,
    ),
  ),
  importIntent: vi.fn((revision: number, document: unknown, description: string) =>
    intent('POST', '/import', { expected_revision: revision, document }, description),
  ),
}
vi.mock('@/api/media/organization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/organization')>()),
  useMediaOrganizationApi: () => api,
}))
const forgetPending = vi.fn()
vi.mock('@/api/media/request', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/media/request')>()),
  forgetPending: (key: string) => forgetPending(key),
}))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))

const { default: SmartDirsPage } =
  await import('@/features/subscriptions/smartDirs/SmartDirsPage.vue')

// 编辑抽屉另有单测：这里只看页面怎么开它、它交回规则后怎么保存
const EditorStub = {
  name: 'SmartDirEditor',
  props: ['open', 'entry', 'entries', 'reference', 'dictionaries', 'busy', 'error'],
  emits: ['save', 'close'],
  template: `<div v-if="open" data-test="editor" :data-entry="entry ? entry.name : ''">
    <span data-test="editor-error">{{ error }}</span></div>`,
}

const saved = (revision: number) => ({
  revision,
  organization: {},
  report: { format: 'mediahelp_tmdb_directory', rules: 0, converted_fields: [], warnings: [] },
})
const putBodies = () =>
  api.saveLegacyRulesIntent.mock.calls.map(([revision, map]) => [
    revision,
    Object.keys(map as object),
  ])

let wrapper: VueWrapper | null = null
async function mountPage() {
  wrapper = mount(SmartDirsPage, {
    global: { stubs: { MediaShell: true, SmartDirEditor: EditorStub } },
  })
  await flushPromises()
  return wrapper
}
const editor = (w: VueWrapper) => w.findComponent(EditorStub)
const names = (w: VueWrapper) => w.findAll('[data-rule]').map((r) => r.attributes('data-rule'))
describe('TMDB 智能目录页', () => {
  async function pick(w: VueWrapper, name: string, text: string) {
    const input = w.find('[data-test="import-file"]')
    // jsdom 的 File 没有 text()（浏览器都有），补上
    const file = Object.assign(new File([text], name, { type: 'application/json' }), {
      text: async () => text,
    })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()
  }

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    for (const fn of [api.send, api.legacyRules, api.reference, api.dictionary, api.nativeRules]) {
      fn.mockReset()
    }
    Object.assign(caps, { status: 'available', available: true, subscriptionBackend: 'native' })
    Object.assign(organization, { available: true, reason: null })
    api.legacyRules.mockResolvedValue(makeLegacyRules(12))
    api.reference.mockResolvedValue(makeReference())
    api.dictionary.mockImplementation(async (name: string) => ({
      items:
        name === 'countries'
          ? [
              { value: 'JP', label: '日本' },
              { value: 'KR', label: '韩国' },
            ]
          : name === 'tv-genres'
            ? [{ value: 16, label: '动画' }]
            : [],
    }))
    confirm.mockResolvedValue(true)
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('按匹配顺序列出规则：目录、条件（用字典里的名字）、命名', async () => {
    const w = await mountPage()
    expect(names(w)).toEqual(['日韩剧', '电影'])
    const first = w.find('[data-rule="日韩剧"]')
    expect(first.text()).toContain('剧集/日韩')
    expect(first.find('[data-test="conditions"]').text()).toBe(
      '起源地区：日本、韩国 · 排除类型：动画',
    )
    expect(first.find('[data-test="naming"]').text()).toBe('作品目录 片名 · 剧集文件 片名 - S01E01')
    expect(w.find('[data-rule="电影"] [data-test="conditions"]').text()).toBe(
      '没有条件：所有作品都用这条',
    )
    expect(api.dictionary).toHaveBeenCalledTimes(4)
  })

  it('整理不可用时整页说明；订阅归 MediaHelp 管时照样能改，写明', async () => {
    Object.assign(organization, { available: false, reason: 'MEDIA_KEY_MISSING' })
    const off = await mountPage()
    expect(off.find('[data-test="feature-unavailable"]').text()).toContain('密钥环缺失')
    expect(api.legacyRules).not.toHaveBeenCalled()
    off.unmount()
    Object.assign(organization, { available: true, reason: null })
    caps.subscriptionBackend = 'mediahelp'
    const w = await mountPage()
    expect(w.text()).toContain('MediaHelp 的订阅按它自己的智能目录')
    expect(w.find('[data-action="add"]').attributes('disabled')).toBeUndefined()
  })

  it('新增：交回的规则加在表的最后，整表保存，成功后关抽屉', async () => {
    const view = saved(13)
    view.report.warnings = [
      { directory: '动漫', field: 'rename_templates.tv', code: 'TEMPLATE_REQUIRES_REVIEW' },
    ] as never
    api.send.mockResolvedValueOnce(view)
    const w = await mountPage()
    await w.find('[data-action="add"]').trigger('click')
    expect(editor(w).find('[data-test="editor"]').attributes('data-entry')).toBe('')
    editor(w).vm.$emit('save', {
      name: '动漫',
      dir: { media_types: ['tv'], path: '动漫', priority: 0.5 },
    })
    await flushPromises()
    expect(putBodies()).toEqual([[12, ['日韩剧', '电影', '动漫']]])
    // 优先级 0.5 最小，排第一个试
    expect(names(w)).toEqual(['动漫', '日韩剧', '电影'])
    expect(editor(w).find('[data-test="editor"]').exists()).toBe(false)
    expect(toast.success).toHaveBeenCalledWith('「动漫」已添加')
    expect(w.find('[data-test="warnings"]').text()).toBe(
      '「动漫」的 rename_templates.tv 用的模板要再看一下',
    )
  })

  it('编辑时改名：留在表里原来的位置', async () => {
    api.send.mockResolvedValueOnce(saved(13))
    const w = await mountPage()
    await w.find('[data-rule="日韩剧"] [data-action="edit"]').trigger('click')
    expect(editor(w).find('[data-test="editor"]').attributes('data-entry')).toBe('日韩剧')
    editor(w).vm.$emit('save', {
      name: '亚洲剧',
      dir: { media_types: ['tv'], path: 'x', priority: 1 },
    })
    await flushPromises()
    expect(putBodies()).toEqual([[12, ['亚洲剧', '电影']]])
  })

  it('版本变了但规则没变（别处改了订阅设置）：按新版本自动再发一次', async () => {
    api.send
      .mockRejectedValueOnce(new ApiError('配置版本已变化', 409, 'REVISION_CONFLICT', {}))
      .mockResolvedValueOnce(saved(15))
    const w = await mountPage()
    api.legacyRules.mockResolvedValueOnce(makeLegacyRules(14))
    await w.find('[data-rule="电影"] [data-action="remove"]').trigger('click')
    await flushPromises()
    expect(putBodies()).toEqual([
      [12, ['日韩剧']],
      [14, ['日韩剧']],
    ])
    expect(names(w)).toEqual(['日韩剧'])
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('规则被别处改了：换成最新的列表，抽屉留着写明再保存一次', async () => {
    api.send.mockRejectedValueOnce(new ApiError('配置版本已变化', 409, 'REVISION_CONFLICT', {}))
    const w = await mountPage()
    const latest = makeLegacyRules(14)
    latest.tmdbDirectoryConfig = { 别处加的: { media_types: ['movie'], path: 'y', priority: 3 } }
    api.legacyRules.mockResolvedValueOnce(latest)
    await w.find('[data-rule="电影"] [data-action="edit"]').trigger('click')
    editor(w).vm.$emit('save', {
      name: '电影',
      dir: { media_types: ['movie'], path: 'z', priority: 5 },
    })
    await flushPromises()
    expect(api.send).toHaveBeenCalledTimes(1)
    expect(names(w)).toEqual(['别处加的'])
    expect(w.find('[data-test="editor-error"]').text()).toContain('刚被别处改过')
  })
  it('删除先确认，取消就不发', async () => {
    confirm.mockResolvedValueOnce(false)
    const w = await mountPage()
    await w.find('[data-rule="电影"] [data-action="remove"]').trigger('click')
    await flushPromises()
    expect(confirm.mock.calls[0][0].message).toContain('已经放好的文件不动')
    expect(api.send).not.toHaveBeenCalled()
  })

  it('没收到结果：页面顶部提示，再试发同一个请求；不再试就重新读取', async () => {
    api.send.mockImplementationOnce(async (sent: { state: string }) => {
      sent.state = 'unknown'
      throw new WriteOutcomeUnknownError(sent as never, new Error('timeout'))
    })
    api.send.mockResolvedValueOnce(saved(13))
    const w = await mountPage()
    await w.find('[data-action="add"]').trigger('click')
    editor(w).vm.$emit('save', {
      name: '动漫',
      dir: { media_types: ['tv'], path: 'a', priority: 9 },
    })
    await flushPromises()
    // 抽屉交给顶部的提示
    expect(editor(w).find('[data-test="editor"]').exists()).toBe(false)
    expect(w.find('.m-unknown-outcome').text()).toContain('添加智能目录「动漫」')
    await w.find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    const [first, second] = api.send.mock.calls.map(([sent]) => sent)
    expect(second).toBe(first)
    expect(names(w)).toContain('动漫')
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('没收到结果时放下请求：忘掉幂等键，重新读取', async () => {
    api.send.mockImplementationOnce(async (sent: { state: string; key: string }) => {
      sent.state = 'unknown'
      throw new WriteOutcomeUnknownError(sent as never, new Error('timeout'))
    })
    const w = await mountPage()
    await w.find('[data-rule="电影"] [data-action="remove"]').trigger('click')
    await flushPromises()
    const key = api.send.mock.calls[0][0].key
    await w.find('button[data-action="dismiss"]').trigger('click')
    await flushPromises()
    expect(forgetPending).toHaveBeenCalledWith(key)
    expect(api.legacyRules).toHaveBeenCalledTimes(2)
  })

  it('原生规则在别处改过、旧格式读不出来：说明，可以清空重来', async () => {
    api.legacyRules.mockReset()
    api.legacyRules.mockRejectedValue(
      new ApiError('当前原生规则已变更或没有旧格式来源', 422, 'VALIDATION_ERROR', {}),
    )
    api.nativeRules.mockResolvedValue({ revision: 20, items: [{}, {}, {}] })
    const w = await mountPage()
    const card = w.find('[data-test="diverged"]')
    expect(card.text()).toContain('当前原生规则已变更或没有旧格式来源')
    expect(card.text()).toContain('现在的 3 条整理规则')
    expect(w.find('[data-action="add"]').attributes('disabled')).toBeDefined()
    expect(w.find('[data-action="export"]').attributes('disabled')).toBeDefined()
    // 导入也行：用原生规则那边拿到的版本号
    confirm.mockResolvedValueOnce(false)
    await pick(w, 'mh.json', JSON.stringify({ tmdbDirectoryConfig: {} }))
    expect(confirm.mock.calls[0][0].message).toBe('用「mh.json」里的 0 条规则替换现在的 3 条？')
    confirm.mockClear()
    api.send.mockResolvedValueOnce(saved(21))
    await w.find('[data-action="start-over"]').trigger('click')
    await flushPromises()
    expect(confirm.mock.calls[0][0].message).toContain('会删掉现在的 3 条整理规则')
    expect(putBodies()).toEqual([[20, []]])
    expect(w.find('[data-test="diverged"]').exists()).toBe(false)
    expect(w.find('[data-test="empty"]').exists()).toBe(true)
  })

  it('读不出来时说明原因，可以重试', async () => {
    api.reference.mockRejectedValueOnce(new ApiError('服务暂不可用', 503, 'UPSTREAM_ERROR', {}))
    const w = await mountPage()
    expect(w.find('[data-test="load-error"]').text()).toContain('智能目录没读到')
    await w.find('[data-test="load-error"] button').trigger('click')
    await flushPromises()
    expect(names(w)).toEqual(['日韩剧', '电影'])
  })
  it('导入：不是 JSON、不是 MediaHelp 格式时说明，不发请求', async () => {
    const w = await mountPage()
    await pick(w, 'a.json', '{oops')
    expect(toast.error).toHaveBeenLastCalledWith('「a.json」不是有效的 JSON 文件')
    await pick(w, 'b.json', JSON.stringify({ format: 'subnotifyhub_organization', version: 1 }))
    expect(toast.error).toHaveBeenLastCalledWith(
      '这是本程序导出的整理配置，这里只能导入 MediaHelp 的 TMDB 智能目录',
    )
    expect(api.importIntent).not.toHaveBeenCalled()
  })

  it('导入 MediaHelp 文件：确认替换几条，带版本发出去，成功后重新读取', async () => {
    api.send.mockResolvedValueOnce(saved(13))
    const w = await mountPage()
    const file = {
      version: '1.0',
      tmdbDirectoryConfig: { 动漫: { media_types: ['tv'], path: 'a', priority: 1 } },
    }
    api.legacyRules.mockResolvedValueOnce({
      revision: 13,
      tmdbDirectoryConfig: file.tmdbDirectoryConfig,
    })
    await pick(w, 'mh.json', JSON.stringify(file))
    expect(confirm.mock.calls[0][0].message).toBe('用「mh.json」里的 1 条规则替换现在的 2 条？')
    expect(api.importIntent.mock.calls[0][0]).toBe(12)
    expect(api.importIntent.mock.calls[0][1]).toEqual({ ...file, exportTime: '' })
    expect(names(w)).toEqual(['动漫'])
    expect(toast.success).toHaveBeenCalledWith('已导入 1 条智能目录')
  })

  it('导出：读 MediaHelp 格式，下载成 JSON 文件', async () => {
    const created = vi.fn(() => 'blob:rules')
    const revoked = vi.fn()
    Object.assign(URL, { createObjectURL: created, revokeObjectURL: revoked })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    api.exportDocument.mockResolvedValueOnce({ revision: 12, document: { version: '1.0' } })
    const w = await mountPage()
    await w.find('[data-action="export"]').trigger('click')
    await flushPromises()
    expect(api.exportDocument).toHaveBeenCalledWith('mediahelp')
    expect(click).toHaveBeenCalledTimes(1)
    expect((click.mock.instances[0] as unknown as HTMLAnchorElement).download).toMatch(
      /^tmdb-smart-dirs-\d{4}-\d{2}-\d{2}\.json$/,
    )
    expect(revoked).toHaveBeenCalledWith('blob:rules')
    click.mockRestore()
  })
})
