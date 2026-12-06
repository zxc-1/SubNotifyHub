import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import StrmTaskEditor from '@/features/strm/components/StrmTaskEditor.vue'
import type { StrmDefaults, TaskSave } from '@/features/strm/taskDraft'
import type { StrmTaskView } from '@/types/media'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'
import { makeStrmTask } from '../../../fixtures/media/strm'

// 抽屉本身另有单测：这里只要它把内容和底栏画出来
const DrawerStub = {
  props: { open: Boolean, title: String },
  emits: ['close'],
  template: `<div v-if="open" data-test="drawer"><h3>{{ title }}</h3><slot /><slot name="footer" /></div>`,
}
// 目录选择器另有单测：这里点一下就选中目录 900
const PickerStub = {
  props: { modelValue: Object, accounts: Array, hideAccount: Boolean, disabled: Boolean },
  emits: ['update:modelValue'],
  template: `<button type="button" data-test="pick-dir" :data-root="modelValue.root_id"
    @click="$emit('update:modelValue', { binding_id: modelValue.binding_id, root_id: '900' })">
    {{ modelValue.root_id }}</button>`,
}

const A115 = makeCloudAccount({ binding_id: 'b115', is_default: true, default_root_id: '2345' })
const QUARK = makeCloudAccount({
  binding_id: 'bquark',
  provider_id: 'quark',
  name: '夸克',
  is_default: false,
  default_root_id: '55',
})
const OFF = makeCloudAccount({
  binding_id: 'b189',
  provider_id: 'cloud189',
  name: '天翼',
  is_default: false,
  state: 'unavailable',
})
const DEFAULTS: StrmDefaults = { base_url: 'http://10.0.0.2:8000', timeout_seconds: 10800 }
const TASK = makeStrmTask({
  task_id: 't1',
  name: '115 电影',
  binding_id: 'b115',
  base_url: 'http://192.168.1.10:8000',
  next_run_at_ms: Date.UTC(2026, 11, 7, 0, 0),
  path_mappings: [
    { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
    { mapping_id: 'm2', cloud_root_id: '77', output_root: '/strm/docs', enabled: false },
  ],
})

let wrapper: VueWrapper | null = null
async function open(task: StrmTaskView | null, props: Record<string, unknown> = {}) {
  wrapper = mount(StrmTaskEditor, {
    props: { open: false, task, accounts: [A115, QUARK, OFF], defaults: DEFAULTS, ...props },
    global: { stubs: { Drawer: DrawerStub, CloudDirPicker: PickerStub } },
    attachTo: document.body,
  })
  // 打开时才按传进来的任务取草稿
  await wrapper.setProps({ open: true })
  return wrapper
}
const field = (w: VueWrapper, name: string) => w.find<HTMLInputElement>(`[data-field="${name}"]`)
const mapping = (w: VueWrapper, id: string) => w.find(`[data-mapping="${id}"]`)
const saved = (w: VueWrapper) => (w.emitted('save') ?? []) as Array<[TaskSave]>
const clickSave = (w: VueWrapper) => w.find('[data-action="save-task"]').trigger('click')

describe('新建 STRM 任务', () => {
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('默认用核验过的默认账号和它的默认目录；填好名称和输出目录就能新建', async () => {
    const w = await open(null)
    expect(w.find('h3').text()).toBe('新建 STRM 任务')
    expect(field(w, 'binding_id').element.value).toBe('b115')
    expect(mapping(w, 'm1').find('[data-test="pick-dir"]').attributes('data-root')).toBe('2345')
    await field(w, 'name').setValue('115 电影')
    await mapping(w, 'm1').find('[data-field="output_root"]').setValue('/strm/movies')
    expect(w.find('[data-action="save-task"]').text()).toBe('新建任务')
    await clickSave(w)
    expect(saved(w)).toEqual([
      [
        {
          kind: 'create',
          definition: {
            name: '115 电影',
            binding_id: 'b115',
            base_url: '',
            enabled: true,
            schedule: { enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' },
            path_mappings: [
              {
                mapping_id: 'm1',
                cloud_root_id: '2345',
                output_root: '/strm/movies',
                enabled: true,
              },
            ],
            postprocess: { emby_refresh: false, notify: false },
            task_timeout_seconds: null,
          },
        },
      ],
    ])
  })

  it('点保存前不报错；点了才在字段旁写原因，光标到第一个错的地方，不提交', async () => {
    const w = await open(null)
    expect(w.findAll('.ste-error')).toHaveLength(0)
    await clickSave(w)
    expect(saved(w)).toEqual([])
    expect(w.text()).toContain('名称不能空着')
    expect(mapping(w, 'm1').find('[data-error="output_root"]').text()).toBe('填输出目录')
    expect(document.activeElement).toBe(field(w, 'name').element)
  })

  it('换账号：目录回到新账号的默认目录；没核验的账号选不了', async () => {
    const w = await open(null)
    const off = field(w, 'binding_id').find<HTMLOptionElement>('option[value="b189"]')
    expect(off.element.disabled).toBe(true)
    expect(off.text()).toContain('（未核验）')
    await field(w, 'binding_id').setValue('bquark')
    expect(mapping(w, 'm1').find('[data-test="pick-dir"]').attributes('data-root')).toBe('55')
  })

  it('一个核验过的账号都没有时写明要先核验', async () => {
    const w = await open(null, { accounts: [OFF] })
    expect(w.find('[data-test="no-accounts"]').exists()).toBe(true)
    await field(w, 'name').setValue('x')
    await clickSave(w)
    expect(saved(w)).toEqual([])
    expect(w.text()).toContain('选一个网盘账号')
  })

  it('播放地址：设置里有默认的就写出来；设置里没有时要填，说明不重复报错的话', async () => {
    const w = await open(null)
    expect(field(w, 'base_url').attributes('placeholder')).toBe('http://10.0.0.2:8000')
    expect(w.text()).toContain('空着用 STRM 设置里的默认地址（http://10.0.0.2:8000）')
    wrapper?.unmount()
    const bare = await open(null, { defaults: { base_url: '', timeout_seconds: 10800 } })
    // 点保存前不报错，说明写去哪里填默认地址
    expect(bare.find('[data-test="url-note"]').text()).toContain(
      '先在「STRM 设置」里填默认播放地址',
    )
    await field(bare, 'name').setValue('x')
    await mapping(bare, 'm1').find('[data-field="output_root"]').setValue('/strm/x')
    await clickSave(bare)
    expect(saved(bare)).toEqual([])
    expect(bare.text()).toContain('STRM 设置里没有默认播放地址，这里要填')
    // 报错和下面的说明不是同一句话
    expect(bare.text().split('STRM 设置里没有默认播放地址')).toHaveLength(2)
  })

  it('加映射、选目录、删映射；最后一条删掉也能存（运行时什么也不生成）', async () => {
    const w = await open(null)
    await w.find('[data-action="add-mapping"]').trigger('click')
    const second = mapping(w, 'm2')
    // 新映射也从账号的默认目录开始；和第一条同一个目录时要换
    expect(second.find('[data-test="pick-dir"]').attributes('data-root')).toBe('2345')
    await field(w, 'name').setValue('x')
    await mapping(w, 'm1').find('[data-field="output_root"]').setValue('/strm/a')
    await second.find('[data-field="output_root"]').setValue('/strm/b')
    await clickSave(w)
    expect(second.find('[data-error="dir"]').text()).toBe('和上面一条开着的映射是同一个云盘目录')
    await second.find('[data-test="pick-dir"]').trigger('click')
    await clickSave(w)
    const [[first]] = saved(w)
    expect(first.kind === 'create' && first.definition.path_mappings).toEqual([
      { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/a', enabled: true },
      { mapping_id: 'm2', cloud_root_id: '900', output_root: '/strm/b', enabled: true },
    ])
    await mapping(w, 'm1').find('[data-action="remove-mapping"]').trigger('click')
    await mapping(w, 'm2').find('[data-action="remove-mapping"]').trigger('click')
    expect(w.find('[data-test="no-mappings"]').exists()).toBe(true)
    await clickSave(w)
    expect(saved(w)).toHaveLength(2)
  })

  it('定时：开了才填频率和时区；超时写分钟，提示写全局的', async () => {
    const w = await open(null)
    expect(field(w, 'timezone').exists()).toBe(false)
    expect(w.text()).toContain('空着按全局：3 小时')
    await field(w, 'schedule-enabled').setValue(true)
    await field(w, 'timezone').setValue('Mars/Base')
    await field(w, 'name').setValue('x')
    await mapping(w, 'm1').find('[data-field="output_root"]').setValue('/strm/x')
    await w.find('[data-field="timeout"] input, input[data-field="timeout"]').setValue('45')
    await clickSave(w)
    expect(saved(w)).toEqual([])
    expect(w.text()).toContain('认不出这个时区')
    await field(w, 'timezone').setValue('Asia/Tokyo')
    await field(w, 'emby_refresh').setValue(true)
    await clickSave(w)
    const [[sent]] = saved(w)
    expect(sent.kind === 'create' && sent.definition).toMatchObject({
      schedule: { enabled: true, cron: '0 */6 * * *', timezone: 'Asia/Tokyo' },
      task_timeout_seconds: 2700,
      postprocess: { emby_refresh: true, notify: false },
    })
  })
})

describe('编辑 STRM 任务', () => {
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('账号只显示不能换；没改时保存点不了', async () => {
    const w = await open(TASK)
    expect(w.find('h3').text()).toBe('编辑「115 电影」')
    expect(field(w, 'binding_id').exists()).toBe(false)
    expect(w.find('[data-test="account"]').text()).toBe('115 · 115 主账号')
    const button = w.find('[data-action="save-task"]')
    expect(button.text()).toBe('没有改动')
    expect(button.attributes('disabled')).toBeDefined()
    await field(w, 'name').setValue('115 电影 4K')
    await clickSave(w)
    expect(saved(w)).toEqual([[{ kind: 'update', changes: { name: '115 电影 4K' } }]])
  })

  it('改了目录、删了映射都写明后果；新加的映射不复用删掉的 ID', async () => {
    const w = await open(TASK)
    await mapping(w, 'm1').find('[data-field="output_root"]').setValue('/strm/movies-4k')
    expect(mapping(w, 'm1').find('[data-test="moved"]').exists()).toBe(true)
    await mapping(w, 'm2').find('[data-action="remove-mapping"]').trigger('click')
    expect(w.find('[data-test="removed"]').text()).toContain('删掉的 1 条映射不再生成')
    await w.find('[data-action="add-mapping"]').trigger('click')
    expect(mapping(w, 'm3').exists()).toBe(true)
    expect(mapping(w, 'm3').find('[data-test="moved"]').exists()).toBe(false)
    await mapping(w, 'm3').find('[data-test="pick-dir"]').trigger('click')
    await mapping(w, 'm3').find('[data-field="output_root"]').setValue('/strm/kids')
    await clickSave(w)
    expect(saved(w)).toEqual([
      [
        {
          kind: 'update',
          changes: {
            path_mappings: [
              {
                mapping_id: 'm1',
                cloud_root_id: '2345',
                output_root: '/strm/movies-4k',
                enabled: true,
              },
              { mapping_id: 'm3', cloud_root_id: '900', output_root: '/strm/kids', enabled: true },
            ],
          },
        },
      ],
    ])
  })

  it('改了播放地址提醒要跑修复；空着时说明已有的映射保留原地址', async () => {
    const w = await open(TASK)
    expect(w.find('[data-test="url-changed"]').exists()).toBe(false)
    expect(w.text()).toContain('已有的映射保留原来的地址')
    await field(w, 'base_url').setValue('http://192.168.1.20:8000')
    expect(w.find('[data-test="url-changed"]').text()).toContain('「修复」')
  })

  it('定时没改时写后端算的下次运行；改了就写保存后再算', async () => {
    const w = await open(TASK)
    expect(w.find('[data-test="cron-next"]').text()).toContain('下次运行：')
    await field(w, 'timezone').setValue('Asia/Tokyo')
    expect(w.find('[data-test="cron-next"]').text()).toContain('保存后按 Asia/Tokyo 时区算')
  })

  it('后端报的字段写在对应位置，改了就不再显示；保存失败的原因写在底栏', async () => {
    const w = await open(TASK, {
      serverErrors: { 'mapping:m2:output_root': '格式不对', base_url: '格式不对' },
      error: '目录不在允许的范围内',
    })
    expect(mapping(w, 'm2').find('[data-error="output_root"]').text()).toBe('格式不对')
    expect(w.find('[data-test="save-error"]').text()).toBe('目录不在允许的范围内')
    await field(w, 'name').setValue('改个名')
    expect(mapping(w, 'm2').find('[data-error="output_root"]').exists()).toBe(false)
    // 页面又传来新的一批（再保存又失败了）：重新显示
    await w.setProps({ serverErrors: { base_url: '还是不对' } })
    expect(w.text()).toContain('还是不对')
  })

  it('保存中按钮都点不了；打开期间页面重读任务不冲掉草稿，重新打开才按新的来', async () => {
    const w = await open(TASK)
    await field(w, 'name').setValue('草稿里的名字')
    await w.setProps({ busy: true, task: { ...TASK, name: '别处改的', revision: 4 } })
    expect(w.find('[data-action="save-task"]').text()).toBe('保存中…')
    expect(field(w, 'name').element.disabled).toBe(true)
    expect(field(w, 'name').element.value).toBe('草稿里的名字')
    await w.setProps({ busy: false })
    // 只交自己改的字段（和打开时的比）
    await clickSave(w)
    expect(saved(w)).toEqual([[{ kind: 'update', changes: { name: '草稿里的名字' } }]])
    await w.setProps({ open: false })
    await w.setProps({ open: true })
    expect(field(w, 'name').element.value).toBe('别处改的')
    // 比较的底也换成新的：没改就是没有改动
    expect(w.find('[data-action="save-task"]').text()).toBe('没有改动')
  })

  it('同一个抽屉先新建、再编辑别的任务：按打开时传进来的来；打开时带着的错显示出来', async () => {
    const w = await open(null, { serverErrors: { base_url: '格式不对' } })
    await w.setProps({ open: false })
    await w.setProps({ task: TASK, open: true })
    expect(w.find('h3').text()).toBe('编辑「115 电影」')
    expect(field(w, 'name').element.value).toBe('115 电影')
    expect(w.text()).toContain('格式不对')
  })
})
