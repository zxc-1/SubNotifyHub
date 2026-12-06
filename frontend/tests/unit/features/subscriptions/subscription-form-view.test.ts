import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, ref } from 'vue'
import PolicyGroups from '@/features/subscriptions/components/PolicyGroups.vue'
import SubscriptionForm from '@/features/subscriptions/components/SubscriptionForm.vue'
import {
  draftFromDefaults,
  type FormContext,
  type FormDraft,
} from '@/features/subscriptions/subscriptionForm'
import {
  makeCloudAccount,
  makeDefaults,
  makeStrmProfile,
} from '../../../fixtures/media/subscriptions'

const ctx: FormContext = {
  defaults: makeDefaults(),
  sources: [
    { id: 'tg_public', available: true, reason: null },
    { id: 'pansou', available: true, reason: null },
  ],
}
const EXTENSIONS = ['.avi', '.mkv', '.mp4', '.ts']

function form(draft: FormDraft, extra: Record<string, unknown> = {}) {
  return mount(SubscriptionForm, {
    props: {
      modelValue: draft,
      mediaType: 'tv',
      title: '绝命毒师',
      defaults: ctx.defaults.policy,
      sources: ctx.sources,
      accounts: [
        makeCloudAccount(),
        makeCloudAccount({ binding_id: 'binding_q', provider_id: 'quark', name: '夸克' }),
      ],
      profiles: [
        makeStrmProfile(),
        makeStrmProfile({ profile_id: 'profile_q', binding_id: 'binding_q', name: '夸克 STRM' }),
        makeStrmProfile({ profile_id: 'profile_off', enabled: false }),
      ],
      extensions: EXTENSIONS,
      ...extra,
    },
    // 目录选择器自己读接口，另有单测
    global: { stubs: { CloudDirPicker: true } },
  })
}

function groups(draft: FormDraft, extra: Record<string, unknown> = {}) {
  return mount(PolicyGroups, {
    props: {
      modelValue: draft,
      defaults: ctx.defaults.policy,
      sources: ctx.sources,
      extensions: EXTENSIONS,
      ...extra,
    },
  })
}

const last = (w: ReturnType<typeof mount>) =>
  w.emitted('update:modelValue')!.at(-1)![0] as FormDraft

describe('SubscriptionForm', () => {
  it('要生成 STRM 时自动选上这个账号能用的第一个配置；换账号后换成新账号的', async () => {
    const draft = draftFromDefaults(ctx)
    const w = form(draft)
    expect(last(w).strm_profile_id).toBe('profile_1')
    const options = w.findAll('select[data-field="strm_profile_id"] option').map((o) => o.text())
    expect(options).toEqual(['选择 STRM 配置', '115 剧集 STRM'])
    await w.setProps({
      modelValue: {
        ...draft,
        target: { binding_id: 'binding_q', root_id: '0' },
        strm_profile_id: 'profile_1',
      },
    })
    expect(last(w).strm_profile_id).toBe('profile_q')
  })

  it('关掉生成 STRM 就不显示配置；定时关着写明，打开才有 Cron；电影没有「继续追新集」', async () => {
    const w = form({ ...draftFromDefaults(ctx), generate_strm: false }, { mediaType: 'movie' })
    expect(w.find('select[data-field="strm_profile_id"]').exists()).toBe(false)
    expect(w.find('[data-section="schedule"]').text()).toContain('不定时运行')
    expect(w.find('[data-field="continue_ongoing"]').exists()).toBe(false)
    await w.find('[data-field="schedule_enabled"]').setValue(true)
    expect(last(w).schedule.enabled).toBe(true)
    await w.setProps({ modelValue: last(w) })
    expect(w.find('[data-section="schedule"] select').exists()).toBe(true)
  })

  it('整理三选一：按规则是 null，整理是 true，不整理是 false；名称留空时提示用原名', async () => {
    const w = form(draftFromDefaults(ctx))
    expect(w.find<HTMLInputElement>('[data-field="display_name"]').attributes('placeholder')).toBe(
      '绝命毒师',
    )
    await w.find('select[data-field="organize"]').setValue('no')
    expect(last(w).organize).toBe(false)
    await w.find('select[data-field="organize"]').setValue('yes')
    expect(last(w).organize).toBe(true)
    await w.find('select[data-field="organize"]').setValue('rules')
    expect(last(w).organize).toBeNull()
  })

  it('整理时写明规则路径怎么算（相对接在保存目录下，/ 开头从网盘根目录算）；不整理时不写', async () => {
    const w = form(draftFromDefaults(ctx))
    const hint = () => w.find('[data-test="organize-hint"]')
    expect(hint().text()).toContain('相对路径放在上面选的目录下')
    expect(hint().text()).toContain('以 / 开头的从网盘根目录算')
    await w.setProps({ modelValue: { ...draftFromDefaults(ctx), organize: true } })
    expect(hint().exists()).toBe(true)
    await w.setProps({ modelValue: { ...draftFromDefaults(ctx), organize: false } })
    expect(hint().exists()).toBe(false)
  })

  it('有错误的分区标红并写原因', () => {
    const w = form(draftFromDefaults(ctx), {
      errors: { target: '先选存到哪个网盘目录', files: '最小文件不能比最大文件还大' },
    })
    expect(w.find('[data-section="target"]').classes()).toContain('is-invalid')
    expect(w.find('[data-section="target"]').text()).toContain('先选存到哪个网盘目录')
    expect(w.find('[data-section="files"]').classes()).toContain('is-invalid')
  })
})

describe('PolicyGroups', () => {
  it('跟随默认时写默认值；切到自定义才露出编辑器', async () => {
    const draft = draftFromDefaults(ctx)
    const w = groups(draft)
    expect(w.find('[data-section="quality"] [data-test="summary"]').text()).toBe(
      '默认：最低 1080p，排除 0 项',
    )
    expect(w.find('select[data-field="min_resolution"]').exists()).toBe(false)
    await w.find('[data-section="quality"] [role="radio"]:nth-child(2)').trigger('click')
    expect(last(w).quality.mode).toBe('custom')
    const custom = groups({ ...draft, quality: { ...draft.quality, mode: 'custom' } })
    expect(custom.find('select[data-field="min_resolution"]').exists()).toBe(true)
  })

  it('格式：不限时全亮，点一个变成显式列表去掉它；常用只取后端有的；清空了会提示', async () => {
    const draft = draftFromDefaults(ctx)
    const w = groups({ ...draft, files: { ...draft.files, mode: 'custom' } })
    expect(w.findAll('[data-ext]').every((c) => c.attributes('aria-pressed') === 'true')).toBe(true)
    await w.find('[data-ext=".avi"]').trigger('click')
    expect(last(w).files.extensions).toEqual(['.mkv', '.mp4', '.ts'])
    await w.find('[data-test="ext-common"]').trigger('click')
    expect(last(w).files.extensions).toEqual(['.mkv', '.mp4', '.ts'])
    await w.find('[data-test="ext-all"]').trigger('click')
    expect(last(w).files.extensions).toBeNull()
    const none = groups({ ...draft, files: { ...draft.files, mode: 'custom', extensions: [] } })
    expect(none.find('[data-section="files"]').text()).toContain('什么文件都不会收')
  })

  it('来源：不搜索时写只用自选链接；自定义时能排序和开关', async () => {
    const draft = draftFromDefaults(ctx)
    const off = groups({ ...draft, sources: { ...draft.sources, mode: 'off' } })
    expect(off.find('[data-test="no-search"]').exists()).toBe(true)
    const custom = groups({ ...draft, sources: { ...draft.sources, mode: 'custom' } })
    await custom.find('[data-item="tg_public"] [data-move="down"]').trigger('click')
    expect(last(custom).sources.items.map((i) => i.id)).toEqual(['pansou', 'tg_public'])
  })

  it('秒传是「跟随默认（关）/ 开 / 关」；验链填的不是数字原样交给校验', async () => {
    const draft = draftFromDefaults(ctx)
    const w = groups({ ...draft, validation: { ...draft.validation, mode: 'custom' } })
    const rapid = w.findAll('[data-section="rapid"] [role="radio"]').map((b) => b.text())
    expect(rapid).toEqual(['跟随默认（关）', '开', '关'])
    await w.findAll('[data-section="rapid"] [role="radio"]')[2].trigger('click')
    expect(last(w).rapid).toBe('off')
    await w.find('[data-field="max_attempted"]').setValue('abc')
    expect(Number.isNaN(last(w).validation.max_attempted)).toBe(true)
    await w.find('[data-field="interval_seconds"]').setValue('0.5')
    expect(last(w).validation.interval_seconds).toBe(0.5)
  })

  it('验链间隔能一个字一个字打 0.5；填错时输入框留着原样（不显示 NaN）', async () => {
    const draft = ref<FormDraft>(draftFromDefaults(ctx))
    draft.value.validation.mode = 'custom'
    const Host = defineComponent({
      setup: () => () =>
        h(PolicyGroups, {
          modelValue: draft.value,
          defaults: ctx.defaults.policy,
          sources: ctx.sources,
          extensions: EXTENSIONS,
          'onUpdate:modelValue': (next: FormDraft) => (draft.value = next),
        }),
    })
    const w = mount(Host)
    const gap = w.find<HTMLInputElement>('input[data-field="interval_seconds"]')
    await gap.setValue('0.')
    expect(gap.element.value).toBe('0.')
    await gap.setValue('0.5')
    expect(draft.value.validation.interval_seconds).toBe(0.5)
    const tries = w.find<HTMLInputElement>('input[data-field="max_attempted"]')
    await tries.setValue('.')
    expect(tries.element.value).toBe('.')
    expect(Number.isNaN(draft.value.validation.max_attempted)).toBe(true)
  })

  it('搜索关键词能接着打逗号（按 v-model 重新渲染时不吞字）', async () => {
    const draft = ref<FormDraft>(draftFromDefaults(ctx))
    draft.value.keywords.mode = 'custom'
    const Host = defineComponent({
      setup: () => () =>
        h(PolicyGroups, {
          modelValue: draft.value,
          defaults: ctx.defaults.policy,
          sources: ctx.sources,
          extensions: EXTENSIONS,
          'onUpdate:modelValue': (next: FormDraft) => (draft.value = next),
        }),
    })
    const input = mount(Host).find<HTMLInputElement>('input[data-field="keywords"]')
    await input.setValue('Breaking Bad,')
    expect(input.element.value).toBe('Breaking Bad,')
    await input.setValue('Breaking Bad, 绝命毒师')
    expect(draft.value.keywords.value).toEqual(['Breaking Bad', '绝命毒师'])
  })
})
