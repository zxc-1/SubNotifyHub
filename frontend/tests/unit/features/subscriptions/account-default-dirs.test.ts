import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import type { CloudAccountView } from '@/types/media'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'

let seq = 0
const dirs = {
  send: vi.fn(),
  accountIntent: vi.fn(
    (bindingId: string, revision: number, changes: Record<string, unknown>, description: string) =>
      reactive({
        key: `key_${++seq}`,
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
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: AccountDefaultDirs } =
  await import('@/features/subscriptions/settings/components/AccountDefaultDirs.vue')

// 目录选择器另有单测：这里只要它选了一个目录（这一行自己的账号，目录 999）
const DirPicker = {
  props: { accounts: Array, modelValue: Object, disabled: Boolean, hideAccount: Boolean },
  emits: ['update:modelValue'],
  template: `<div data-test="dir-picker" :data-hide-account="hideAccount">
    <span data-test="dir-value">{{ modelValue.binding_id }}:{{ modelValue.root_id }}</span>
    <button type="button" data-test="pick-999" :disabled="disabled"
      @click="$emit('update:modelValue', { binding_id: accounts[0].binding_id, root_id: '999' })" />
    <button type="button" data-test="pick-same" :disabled="disabled"
      @click="$emit('update:modelValue', { ...modelValue })" />
  </div>`,
}

const ACCOUNTS: CloudAccountView[] = [
  makeCloudAccount(),
  makeCloudAccount({
    binding_id: 'binding_quark',
    provider_id: 'quark',
    name: '夸克',
    default_root_id: '0',
    revision: 5,
    state: 'needs_verification',
  }),
  makeCloudAccount({ binding_id: 'binding_off', name: '旧号', enabled: false }),
]

let wrapper: VueWrapper | null = null
function mountIt(props: Record<string, unknown> = {}) {
  wrapper = mount(AccountDefaultDirs, {
    props: { accounts: ACCOUNTS, ...props },
    global: { stubs: { CloudDirPicker: DirPicker } },
  })
  return wrapper
}
const row = (w: VueWrapper, id: string) => w.find(`[data-account-dir="${id}"]`)

describe('每个账号的默认目录', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    dirs.send.mockReset()
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('一账号一行：现在的默认目录、核验状态；停用的账号不能改', () => {
    const w = mountIt()
    expect(w.findAll('[data-account-dir]').map((r) => r.attributes('data-account-dir'))).toEqual([
      'binding_115',
      'binding_quark',
      'binding_off',
    ])
    expect(row(w, 'binding_115').text()).toContain('115 · 115 主账号')
    expect(row(w, 'binding_115').find('[data-test="dir-value"]').text()).toBe('binding_115:2345')
    expect(
      row(w, 'binding_115').find('[data-test="dir-picker"]').attributes('data-hide-account'),
    ).toBe('true')
    expect(row(w, 'binding_quark').text()).toContain('未核验')
    expect(row(w, 'binding_off').text()).toContain('已停用')
    expect(row(w, 'binding_off').find('[data-test="dir-picker"]').exists()).toBe(false)
  })

  it('选了目录马上保存（带账号自己的版本号），成功后交出新的账号', async () => {
    const updated = makeCloudAccount({
      binding_id: 'binding_quark',
      provider_id: 'quark',
      name: '夸克',
      default_root_id: '999',
      revision: 6,
    })
    let finish: (view: CloudAccountView) => void = () => {}
    dirs.send.mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
    const w = mountIt()
    await row(w, 'binding_quark').find('[data-test="pick-999"]').trigger('click')
    // 保存时这一行不能再选
    expect(row(w, 'binding_quark').text()).toContain('保存中…')
    expect(
      row(w, 'binding_quark').find('[data-test="pick-999"]').attributes('disabled'),
    ).toBeDefined()
    finish(updated)
    await flushPromises()
    expect(dirs.accountIntent).toHaveBeenCalledWith(
      'binding_quark',
      5,
      { default_root_id: '999' },
      '改「夸克 · 夸克」的默认目录',
    )
    expect(w.emitted('updated')).toEqual([[updated]])
    expect(toast.success).toHaveBeenCalledWith('「夸克 · 夸克」的默认目录已保存')
  })

  it('选的还是原来的目录就不发请求', async () => {
    const w = mountIt()
    await row(w, 'binding_115').find('[data-test="pick-same"]').trigger('click')
    expect(dirs.accountIntent).not.toHaveBeenCalled()
  })

  it('账号被别处改过（409）：要求重读账号，这一行写明再选一次', async () => {
    dirs.send.mockRejectedValueOnce(
      new ApiError('账号版本已变化', 409, 'REVISION_CONFLICT', { current_revision: 6 }),
    )
    const w = mountIt()
    await row(w, 'binding_quark').find('[data-test="pick-999"]').trigger('click')
    await flushPromises()
    expect(w.emitted('reload')).toHaveLength(1)
    expect(row(w, 'binding_quark').find('[role="alert"]').text()).toBe(
      '这个账号刚被别处改过，已经重新读取，请再选一次。',
    )
    expect(w.emitted('updated')).toBeUndefined()
  })

  it('后端不认这个目录：这一行写原因', async () => {
    dirs.send.mockRejectedValueOnce(
      new ApiError('默认目标必须是该账号中的目录', 422, 'VALIDATION_ERROR', {}),
    )
    const w = mountIt()
    await row(w, 'binding_115').find('[data-test="pick-999"]').trigger('click')
    await flushPromises()
    expect(row(w, 'binding_115').find('[role="alert"]').text()).toBe(
      '填写的内容不符合要求：默认目标必须是该账号中的目录',
    )
    expect(w.emitted('reload')).toBeUndefined()
  })

  it('没收到结果：这一行提示，「再试」发同一个请求', async () => {
    dirs.send.mockImplementationOnce(async (intent: WriteIntent) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent, new Error('timeout'))
    })
    dirs.send.mockResolvedValueOnce(makeCloudAccount({ default_root_id: '999', revision: 3 }))
    const w = mountIt()
    await row(w, 'binding_115').find('[data-test="pick-999"]').trigger('click')
    await flushPromises()
    expect(row(w, 'binding_115').find('.m-unknown-outcome').text()).toContain(
      '改「115 · 115 主账号」的默认目录',
    )
    await row(w, 'binding_115').find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    const [first, second] = dirs.send.mock.calls.map(([intent]) => intent)
    expect(second).toBe(first)
    expect(row(w, 'binding_115').find('.m-unknown-outcome').exists()).toBe(false)
    expect(w.emitted('updated')).toHaveLength(1)
  })

  it('没收到结果时也可以不再试，收起提示', async () => {
    dirs.send.mockImplementationOnce(async (intent: WriteIntent) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent, new Error('timeout'))
    })
    const w = mountIt()
    await row(w, 'binding_115').find('[data-test="pick-999"]').trigger('click')
    await flushPromises()
    await row(w, 'binding_115').find('button[data-action="dismiss"]').trigger('click')
    expect(row(w, 'binding_115').find('.m-unknown-outcome').exists()).toBe(false)
    expect(dirs.send).toHaveBeenCalledTimes(1)
  })

  it('只读时不能选；没有账号时说明', () => {
    const ro = mountIt({ disabled: true })
    expect(
      ro.findAll('[data-test="pick-999"]').every((b) => b.attributes('disabled') !== undefined),
    ).toBe(true)
    ro.unmount()
    const empty = mountIt({ accounts: [] })
    expect(empty.find('[data-test="no-accounts"]').exists()).toBe(true)
  })
})
