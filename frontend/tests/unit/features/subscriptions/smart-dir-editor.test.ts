import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import SmartDirEditor, {
  type DictionaryState,
} from '@/features/subscriptions/smartDirs/components/SmartDirEditor.vue'
import { entriesOf, type SmartDirEntry } from '@/features/subscriptions/smartDirs/smartDirs'
import { makeLegacyRules, makeReference, PRESET_IDS } from '../../../fixtures/media/organization'

// 抽屉本身另有单测：这里只要它把内容和底栏画出来
const DrawerStub = {
  props: { open: Boolean, title: String },
  emits: ['close'],
  template: `<div v-if="open" data-test="drawer"><h3>{{ title }}</h3><slot /><slot name="footer" /></div>`,
}

const ENTRIES = entriesOf(makeLegacyRules().tmdbDirectoryConfig)
const READY: Record<string, DictionaryState> = {
  'movie-genres': { state: 'ready', options: [{ value: '16', label: '动画' }] },
  'tv-genres': {
    state: 'ready',
    options: [
      { value: '16', label: '动画' },
      { value: '99', label: '纪录' },
    ],
  },
  countries: {
    state: 'ready',
    options: [
      { value: 'JP', label: '日本' },
      { value: 'KR', label: '韩国' },
    ],
  },
  languages: { state: 'failed', options: [] },
}

let wrapper: VueWrapper | null = null
async function open(entry: SmartDirEntry | null, props: Record<string, unknown> = {}) {
  wrapper = mount(SmartDirEditor, {
    props: {
      open: false,
      entry,
      entries: ENTRIES,
      reference: makeReference(),
      dictionaries: READY,
      ...props,
    },
    global: { stubs: { Drawer: DrawerStub } },
  })
  // 打开时才按传进来的规则取草稿
  await wrapper.setProps({ open: true })
  return wrapper
}
const input = (w: VueWrapper, field: string) => w.find<HTMLInputElement>(`[data-field="${field}"]`)
const saved = (w: VueWrapper) => w.emitted('save') as Array<[SmartDirEntry]> | undefined

describe('TMDB 智能目录：编辑一条', () => {
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('新建：优先级排在最后，两种媒体都选上；没填名称和目录点保存只报错', async () => {
    const w = await open(null)
    expect(w.find('h3').text()).toBe('新增智能目录')
    expect(input(w, 'priority').element.value).toBe('6')
    expect(w.findAll('[data-media]').map((c) => (c.element as HTMLInputElement).checked)).toEqual([
      true,
      true,
    ])
    // 打开时不显示错误
    expect(w.text()).not.toContain('要填名称')
    await w.find('[data-action="save-rule"]').trigger('click')
    expect(w.text()).toContain('要填名称')
    expect(w.text()).toContain('要填目录')
    expect(saved(w)).toBeUndefined()
    await input(w, 'name').setValue('日韩剧')
    await w.find('[data-action="save-rule"]').trigger('click')
    expect(w.text()).toContain('已经有同名的规则')
    await input(w, 'name').setValue(' 动漫 ')
    await input(w, 'path').setValue('动漫')
    await w.find('[data-action="save-rule"]').trigger('click')
    expect(saved(w)?.[0][0]).toEqual({
      name: '动漫',
      dir: {
        media_types: ['movie', 'tv'],
        path: '动漫',
        priority: 6,
        conditions: {},
        title_style: 'simple',
        rename_templates: { movie: null, tv: null },
        min_file_size_gb: null,
        max_file_size_gb: null,
      },
    })
  })

  it('编辑：没改时不能保存；改了目录只写目录', async () => {
    const w = await open(ENTRIES[0])
    const button = w.find('[data-action="save-rule"]')
    expect(button.text()).toBe('没有改动')
    expect(button.attributes('disabled')).toBeDefined()
    await input(w, 'path').setValue('剧集/亚洲')
    await button.trigger('click')
    expect(saved(w)?.[0][0]).toEqual({
      name: '日韩剧',
      dir: { ...ENTRIES[0].dir, path: '剧集/亚洲' },
    })
  })

  it('条件：已有的按字典显示名字；可以移除，也可以加还没用的字段', async () => {
    const w = await open(ENTRIES[0])
    const country = w.find('[data-condition="origin_country"]')
    expect(country.text()).toContain('日本')
    expect(country.text()).toContain('韩国')
    // 已经用了的字段不在「添加条件」里
    const add = w.find<HTMLSelectElement>('[data-test="add-condition"]')
    expect(add.findAll('option').map((o) => o.element.value)).not.toContain('origin_country')
    await add.setValue('release_year')
    expect(w.find('[data-condition="release_year"]').exists()).toBe(true)
    expect(add.element.value).toBe('')
    const year = w.find('[data-condition="release_year"] [data-side="include"] input')
    ;(year.element as HTMLInputElement).value = '2000-2010'
    await year.trigger('input')
    await year.trigger('keydown', { key: 'Enter' })
    await w.find('[data-condition="genre_ids"] [data-action="remove-condition"]').trigger('click')
    await w.find('[data-action="save-rule"]').trigger('click')
    expect(saved(w)?.[0][0].dir.conditions).toEqual({
      origin_country: 'JP,KR',
      release_year: '2000-2010',
    })
  })

  it('字典在读时先等；没读到时直接填代码，写明', async () => {
    const loading = { ...READY, countries: { state: 'loading' as const, options: [] } }
    const w = await open(ENTRIES[0], { dictionaries: loading })
    expect(w.find('[data-condition="origin_country"] [data-test="dict-loading"]').exists()).toBe(
      true,
    )
    await w.setProps({ dictionaries: { ...READY, countries: { state: 'failed', options: [] } } })
    const country = w.find('[data-condition="origin_country"]')
    expect(country.find('[data-test="dict-failed"]').exists()).toBe(true)
    expect(country.find('datalist').exists()).toBe(false)
    // 类型的字典读好了：照常给建议（电影、剧集两本合并，重复的只留一个）
    await w.find('[data-media="movie"]').setValue(true)
    expect(w.findAll('[data-condition="genre_ids"] [data-side="include"] option')).toHaveLength(2)
  })

  it('模板：只给选中的媒体选；改了写进 rename_templates', async () => {
    const w = await open(ENTRIES[0])
    expect(w.findAll('[data-template]').map((s) => s.attributes('data-template'))).toEqual(['tv'])
    const tv = w.find<HTMLSelectElement>('[data-template="tv"]')
    expect(tv.element.value).toBe('tv_plex')
    await tv.setValue('tv_simple')
    await w.find('[data-media="movie"]').setValue(true)
    expect(w.findAll('[data-template]').map((s) => s.attributes('data-template'))).toEqual([
      'movie',
      'tv',
    ])
    await w.find('[data-action="save-rule"]').trigger('click')
    const dir = saved(w)?.[0][0].dir
    expect(dir?.media_types).toEqual(['movie', 'tv'])
    expect(dir?.rename_templates).toEqual({ movie: 'tv_plex', tv: 'tv_simple' })
  })

  it('选中的媒体用不了现在的模板时报错，不保存', async () => {
    const custom = {
      name: '自建',
      dir: { media_types: ['tv'], path: 'x', priority: 2, rename_template: 'my_tv' },
    }
    const reference = makeReference({
      rule_templates: { movie: PRESET_IDS, tv: [...PRESET_IDS, 'my_tv'] },
    })
    const w = await open(custom, { reference })
    await w.find('[data-media="movie"]').setValue(true)
    await w.find('[data-action="save-rule"]').trigger('click')
    expect(w.text()).toContain('电影用不了模板「my_tv」，换一个')
    expect(saved(w)).toBeUndefined()
    // 下拉里也列着它，免得悄悄换掉
    expect(w.find('[data-template="movie"] optgroup[label="用不了的模板"]').exists()).toBe(true)
  })

  it('作品目录名：选自定义时从预设的写法开始改', async () => {
    const w = await open(ENTRIES[1])
    const style = w.find<HTMLSelectElement>('[data-field="title_style"]')
    await style.setValue('with_year')
    expect(w.text()).toContain('写法 {title} ({year})')
    await style.setValue('__custom__')
    expect(input(w, 'title_custom').element.value).toBe('{title} ({year})')
    await input(w, 'title_custom').setValue('{title} - {year}')
    await w.find('[data-action="save-rule"]').trigger('click')
    expect(saved(w)?.[0][0].dir.title_style).toBe('{title} - {year}')
  })

  it('页面传回的保存失败原因写在底栏；保存中不能再点', async () => {
    const w = await open(ENTRIES[1], { error: '后端：目录不安全', busy: true })
    expect(w.find('[data-test="save-error"]').text()).toBe('后端：目录不安全')
    expect(w.find('[data-action="save-rule"]').text()).toBe('保存中…')
    expect(input(w, 'path').attributes('disabled')).toBeDefined()
  })

  it('保存出去以后列表里有了这条：抽屉关上前不闪「同名」的错', async () => {
    const w = await open(null)
    await input(w, 'name').setValue('动漫')
    await input(w, 'path').setValue('动漫')
    await w.find('[data-action="save-rule"]').trigger('click')
    expect(saved(w)).toHaveLength(1)
    await w.setProps({ entries: [...ENTRIES, saved(w)![0][0]] })
    expect(w.text()).not.toContain('已经有同名的规则')
  })

  it('关了再打开换一条：草稿按新的规则重来', async () => {
    const w = await open(ENTRIES[0])
    await input(w, 'path').setValue('改了')
    await w.setProps({ open: false })
    await w.setProps({ entry: ENTRIES[1], open: true })
    expect(input(w, 'path').element.value).toBe('电影')
    expect(input(w, 'name').element.value).toBe('电影')
  })
})
