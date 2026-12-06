// 网盘账号卡片：只列这个面板的网盘、添加、核对、设默认、停用 / 启用、改名、默认目录、删除（在用时列出用途）、
// 115 的回收站密码、版本冲突重读、没收到结果用同一个请求再试。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfirm } from '@/composables/useConfirm'
import { usePrompt } from '@/composables/usePrompt'
import { useToast } from '@/composables/useToast'
import NativeAccountsCard from '@/features/config/components/native/NativeAccountsCard.vue'
import CloudDirPicker from '@/features/media/components/CloudDirPicker.vue'
import type { CloudAccountView, CloudProvider } from '@/types/media'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'
import { makeAccountUsage, makeRecyclePassword } from '../../../fixtures/media/integrations'
import { fail, ok, routeFetch, writes, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()
const ACCOUNTS = '/api/media/cloud-accounts'

const main = makeCloudAccount({
  binding_id: 'b115',
  name: '主账号',
  credential_source: 'settings:CLOUD115_COOKIE',
  revision: 2,
})
const spare = makeCloudAccount({
  binding_id: 'b115b',
  name: '备用',
  is_default: false,
  credential_source: 'settings:CLOUD115_COOKIE',
  revision: 5,
})
const quark = makeCloudAccount({
  binding_id: 'bquark',
  provider_id: 'quark',
  name: '夸克',
  credential_source: 'netdisk:quark',
  default_root_id: '0',
})

function setup(
  accounts: CloudAccountView[],
  routes: Record<string, Handler> = {},
  providers: CloudProvider[] = ['pan115'],
) {
  const calls = routeFetch(fetchMock, {
    [`GET ${ACCOUNTS}`]: () => ok(accounts),
    'GET /api/media/maintenance/recycle-passwords/b115': () =>
      ok(makeRecyclePassword({ binding_id: 'b115', configured: true, revision: 3 })),
    'GET /api/media/maintenance/recycle-passwords/b115b': () =>
      ok(makeRecyclePassword({ binding_id: 'b115b' })),
    ...routes,
  })
  const w = mount(NativeAccountsCard, {
    props: { providers },
    global: {
      plugins: [createPinia()],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  return { w, calls }
}

const row = (w: ReturnType<typeof setup>['w'], id: string) => w.get(`[data-account="${id}"]`)
const toasts = () => useToast().items.map((t) => t.message)

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => {
  useConfirm().answer(false)
  usePrompt().answer(null)
  useToast().items.splice(0)
  vi.unstubAllGlobals()
})

describe('NativeAccountsCard', () => {
  it('只列这个面板的网盘：名字、默认、状态；115 账号读回收站密码', async () => {
    const { w, calls } = setup([main, spare, quark])
    await flushPromises()
    expect(w.findAll('[data-account]').map((r) => r.attributes('data-account'))).toEqual([
      'b115',
      'b115b',
    ])
    expect(row(w, 'b115').text()).toContain('主账号')
    expect(row(w, 'b115').text()).toContain('默认')
    expect(row(w, 'b115').text()).toContain('已核对')
    expect(row(w, 'b115b').text()).not.toContain('默认账号')
    expect(row(w, 'b115').get('[data-role="recycle"]').text()).toContain('已设置')
    expect(row(w, 'b115b').get('[data-role="recycle"]').text()).toContain('没设')
    // 没设过就没有「清掉」
    expect(row(w, 'b115b').find('[data-action="recycle-clear"]').exists()).toBe(false)
    expect(calls.filter((c) => c.path.includes('recycle-passwords'))).toHaveLength(2)
  })

  it('没有账号时写明凭据从哪来，可以直接添加', async () => {
    const { w } = setup([])
    await flushPromises()
    expect(w.get('.na-empty').text()).toBe(
      '还没有 115 账号。先配好上面的 115 Cookie，再在下面起个名字添加。',
    )
    // 中文和 115、Cookie 之间留空格，和别处的写法一致
    expect(w.get('.native-card h3').text()).toBe('原生媒体用的 115 账号')
    expect(w.get('.native-card-desc').text()).toContain(
      '添加和核对时用上面的 115 Cookie 确认是哪个账号',
    )
  })

  it('添加：名字必填；只带网盘和名字；加好以后列出来', async () => {
    const created = makeCloudAccount({ binding_id: 'bnew', name: '新账号', is_default: true })
    const { w, calls } = setup([], { [`POST ${ACCOUNTS}`]: () => ok(created, 201) })
    await flushPromises()
    expect(w.get('[data-action="add"]').attributes('disabled')).toBeDefined()
    await w.get('[data-role="add-name"]').setValue('  新账号 ')
    await w.get('[data-action="add"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0]).toMatchObject({
      method: 'POST',
      path: ACCOUNTS,
      body: { provider_id: 'pan115', name: '新账号' },
    })
    expect(row(w, 'bnew').text()).toContain('新账号')
    expect(toasts()).toContain('已添加「115 · 新账号」')
    expect((w.get('[data-role="add-name"]').element as HTMLInputElement).value).toBe('')
  })

  it('添加失败：同一身份已经有账号、凭据不可用，各自说清楚', async () => {
    let answer = 0
    const { w } = setup([], {
      [`POST ${ACCOUNTS}`]: () =>
        answer++ === 0
          ? fail('ACCOUNT_ALREADY_EXISTS', '这个网盘账号已经添加过，请直接编辑原来的账号')
          : fail('CREDENTIAL_UNAVAILABLE', '请先在集成设置中配置 CLOUD115_COOKIE', 503),
    })
    await flushPromises()
    await w.get('[data-role="add-name"]').setValue('再加一次')
    await w.get('[data-action="add"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-role="add-error"]').text()).toContain('这个账号已经添加过')
    await w.get('[data-action="add"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-role="add-error"]').text()).toContain('读不到上面的 115 Cookie')
  })

  it('秒传面板的卡片：可以选夸克、UC、天翼，交选中的网盘', async () => {
    const { w, calls } = setup(
      [quark],
      {
        [`POST ${ACCOUNTS}`]: () =>
          ok(makeCloudAccount({ binding_id: 'buc', provider_id: 'uc' }), 201),
      },
      ['quark', 'uc', 'cloud189'],
    )
    await flushPromises()
    expect(w.findAll('[data-account]').map((r) => r.attributes('data-account'))).toEqual(['bquark'])
    expect(
      w.findAll('[data-role="add-provider"] option').map((o) => [o.attributes('value'), o.text()]),
    ).toEqual([
      ['quark', '夸克'],
      ['uc', 'UC'],
      ['cloud189', '天翼'],
    ])
    // 不是 115 就没有回收站密码，也不去读
    expect(w.find('[data-role="recycle"]').exists()).toBe(false)
    expect(calls.some((c) => c.path.includes('recycle-passwords'))).toBe(false)
    await w.get('[data-role="add-provider"]').setValue('uc')
    await w.get('[data-role="add-name"]').setValue('UC 盘')
    await w.get('[data-action="add"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ provider_id: 'uc', name: 'UC 盘' })
  })

  it('核对：带账号版本，结果换进列表；身份变了写明要新建', async () => {
    let n = 0
    const { w, calls } = setup([makeCloudAccount({ ...main, state: 'unavailable' })], {
      [`POST ${ACCOUNTS}/b115/verify`]: () =>
        n++ === 0
          ? ok({ ...main, state: 'verified', revision: 3 })
          : fail('ACCOUNT_IDENTITY_CHANGED', '当前凭据属于另一个账号，请为它新建账号'),
    })
    await flushPromises()
    expect(row(w, 'b115').text()).toContain('凭据不可用')
    await row(w, 'b115').get('[data-action="verify"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 2 })
    expect(row(w, 'b115').text()).toContain('已核对')
    expect(toasts()).toContain('核对过了：「115 · 主账号」还是同一个账号')

    await row(w, 'b115').get('[data-action="verify"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[1].body).toEqual({ expected_revision: 3 })
    expect(row(w, 'b115').get('[role="alert"]').text()).toContain('登录的是另一个账号')
  })

  it('设为默认：只给开着、已核对、不是默认的账号；设好以后重读列表', async () => {
    let reads = 0
    const { w, calls } = setup([main, spare], {
      [`GET ${ACCOUNTS}`]: () =>
        ok(
          reads++ === 0
            ? [main, spare]
            : [
                { ...main, is_default: false, revision: 3 },
                { ...spare, is_default: true, revision: 6 },
              ],
        ),
      [`POST ${ACCOUNTS}/b115b/set-default`]: () => ok({ ...spare, is_default: true, revision: 6 }),
    })
    await flushPromises()
    expect(row(w, 'b115').find('[data-action="default"]').exists()).toBe(false)
    await row(w, 'b115b').get('[data-action="default"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0]).toMatchObject({
      path: `${ACCOUNTS}/b115b/set-default`,
      body: { expected_revision: 5 },
    })
    expect(reads).toBe(2)
    expect(row(w, 'b115').find('[data-action="default"]').exists()).toBe(true)
    expect(row(w, 'b115b').find('[data-action="default"]').exists()).toBe(false)
  })

  it('凭据不可用、停用的账号不能设为默认', async () => {
    const broken = makeCloudAccount({ ...spare, binding_id: 'bx', state: 'unavailable' })
    const off = makeCloudAccount({ ...spare, binding_id: 'by', enabled: false, state: 'retired' })
    const { w } = setup([main, broken, off])
    await flushPromises()
    expect(row(w, 'bx').find('[data-action="default"]').exists()).toBe(false)
    expect(row(w, 'by').find('[data-action="default"]').exists()).toBe(false)
    expect(row(w, 'by').text()).toContain('停用的账号不能改默认目录')
  })

  it('停用要确认（取消就不发），停用以后重读；启用不用确认', async () => {
    const { w, calls } = setup([main], {
      [`PATCH ${ACCOUNTS}/b115`]: (call) =>
        ok({ ...main, ...(call.body as object), revision: 3, is_default: false }),
    })
    await flushPromises()
    const { state, answer } = useConfirm()
    void row(w, 'b115').get('[data-action="toggle"]').trigger('click')
    await flushPromises()
    expect(state.open).toBe(true)
    expect(state.title).toBe('停用「115 · 主账号」？')
    answer(false)
    await flushPromises()
    expect(writes(calls)).toHaveLength(0)

    void row(w, 'b115').get('[data-action="toggle"]').trigger('click')
    await flushPromises()
    answer(true)
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 2, enabled: false })
    expect(calls.filter((c) => c.method === 'GET' && c.path === ACCOUNTS)).toHaveLength(2)

    const off = setup([{ ...main, enabled: false, state: 'retired' }], {
      [`PATCH ${ACCOUNTS}/b115`]: () => ok({ ...main, revision: 3 }),
    })
    await flushPromises()
    await row(off.w, 'b115').get('[data-action="toggle"]').trigger('click')
    await flushPromises()
    expect(useConfirm().state.open).toBe(false)
    expect(writes(off.calls)[0].body).toEqual({ expected_revision: 2, enabled: true })
  })

  it('改名：交新名字；空名字不交', async () => {
    const { w, calls } = setup([main], {
      [`PATCH ${ACCOUNTS}/b115`]: () => ok({ ...main, name: '家里', revision: 3 }),
    })
    await flushPromises()
    const { answer } = usePrompt()
    void row(w, 'b115').get('[data-action="rename"]').trigger('click')
    await flushPromises()
    answer('   ')
    await flushPromises()
    expect(writes(calls)).toHaveLength(0)

    void row(w, 'b115').get('[data-action="rename"]').trigger('click')
    await flushPromises()
    answer(' 家里 ')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 2, name: '家里' })
    expect(row(w, 'b115').text()).toContain('家里')
  })

  it('默认目录：在目录选择器里选了就保存', async () => {
    const { w, calls } = setup([main], {
      [`PATCH ${ACCOUNTS}/b115`]: () => ok({ ...main, default_root_id: '777', revision: 3 }),
    })
    await flushPromises()
    row(w, 'b115')
      .findComponent(CloudDirPicker)
      .vm.$emit('update:modelValue', { binding_id: 'b115', root_id: '777' })
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 2, default_root_id: '777' })
    expect(toasts()).toContain('「115 · 主账号」的默认目录已保存')
  })

  it('删除：先查用途；没人用时确认后删，删掉这一行', async () => {
    const { w, calls } = setup([main, spare], {
      [`GET ${ACCOUNTS}/b115b/usage`]: () => ok(makeAccountUsage([])),
      [`DELETE ${ACCOUNTS}/b115b`]: () => ok({ ...spare, enabled: false }),
    })
    await flushPromises()
    const { state, answer } = useConfirm()
    void row(w, 'b115b').get('[data-action="delete"]').trigger('click')
    await flushPromises()
    expect(state.title).toBe('删除「115 · 备用」？')
    expect(state.message).toContain('云盘里的文件不动')
    answer(true)
    await flushPromises()
    const first = writes(calls)[0]
    expect([
      first.method,
      first.path,
      first.query.get('expected_revision'),
      first.query.get('force'),
    ]).toEqual(['DELETE', `${ACCOUNTS}/b115b`, '5', null])
    expect(w.find('[data-account="b115b"]').exists()).toBe(false)
    expect(toasts()).toContain('已删除「115 · 备用」')
  })

  it('删除：在用时列出用途，确认后强制删；取消就不删', async () => {
    const { w, calls } = setup([main, spare], {
      [`GET ${ACCOUNTS}/b115b/usage`]: () =>
        ok(makeAccountUsage([{ kind: 'subscription', id: 's1', name: '绝命毒师' }])),
      [`DELETE ${ACCOUNTS}/b115b`]: () => ok({ ...spare, enabled: false }),
    })
    await flushPromises()
    const { state, answer } = useConfirm()
    void row(w, 'b115b').get('[data-action="delete"]').trigger('click')
    await flushPromises()
    expect(state.message).toContain('还有 1 处在用：订阅「绝命毒师」')
    answer(false)
    await flushPromises()
    expect(writes(calls)).toHaveLength(0)

    void row(w, 'b115b').get('[data-action="delete"]').trigger('click')
    await flushPromises()
    answer(true)
    await flushPromises()
    expect(writes(calls)[0].query.get('force')).toBe('true')
  })

  it('删除默认账号以后重读列表（后端会换默认账号）', async () => {
    let reads = 0
    const { w } = setup([main, spare], {
      [`GET ${ACCOUNTS}`]: () =>
        ok(reads++ === 0 ? [main, spare] : [{ ...spare, is_default: true, revision: 6 }]),
      [`GET ${ACCOUNTS}/b115/usage`]: () => ok(makeAccountUsage([])),
      [`DELETE ${ACCOUNTS}/b115`]: () => ok({ ...main, enabled: false }),
    })
    await flushPromises()
    void row(w, 'b115').get('[data-action="delete"]').trigger('click')
    await flushPromises()
    useConfirm().answer(true)
    await flushPromises()
    expect(reads).toBe(2)
    expect(row(w, 'b115b').text()).toContain('默认账号')
  })

  it('删除时刚好有人用上了（ACCOUNT_IN_USE）：列出用途，确认后强制删', async () => {
    let attempt = 0
    const { w, calls } = setup([spare], {
      [`GET ${ACCOUNTS}/b115b/usage`]: () => ok(makeAccountUsage([])),
      [`DELETE ${ACCOUNTS}/b115b`]: () =>
        attempt++ === 0
          ? fail('ACCOUNT_IN_USE', '该账号仍有任务或播放授权在使用', 409, {
              items: [{ kind: 'strm_profile', id: 'p1', name: '电影 · 映射 1' }],
            })
          : ok({ ...spare, enabled: false }),
    })
    await flushPromises()
    const { state, answer } = useConfirm()
    void row(w, 'b115b').get('[data-action="delete"]').trigger('click')
    await flushPromises()
    answer(true)
    await flushPromises()
    expect(state.open).toBe(true)
    expect(state.message).toContain('STRM 生成配置「电影 · 映射 1」')
    answer(true)
    await flushPromises()
    expect(writes(calls).map((c) => c.query.get('force'))).toEqual([null, 'true'])
    expect(w.find('[data-account="b115b"]').exists()).toBe(false)
  })

  it('回收站密码：设置时输入密码交上去，清掉要确认；版本号用读到的', async () => {
    const { w, calls } = setup([main, spare], {
      'PUT /api/media/maintenance/recycle-passwords/b115b': () =>
        ok(makeRecyclePassword({ binding_id: 'b115b', configured: true, revision: 1 })),
      'PUT /api/media/maintenance/recycle-passwords/b115': () =>
        ok(makeRecyclePassword({ binding_id: 'b115', configured: false, revision: 4 })),
    })
    await flushPromises()
    const { answer: type } = usePrompt()
    void row(w, 'b115b').get('[data-action="recycle-set"]').trigger('click')
    await flushPromises()
    type('s3cret')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 0, password: 's3cret' })
    expect(row(w, 'b115b').get('[data-role="recycle"]').text()).toContain('已设置')

    const { answer } = useConfirm()
    void row(w, 'b115').get('[data-action="recycle-clear"]').trigger('click')
    await flushPromises()
    answer(false)
    await flushPromises()
    expect(writes(calls)).toHaveLength(1)
    void row(w, 'b115').get('[data-action="recycle-clear"]').trigger('click')
    await flushPromises()
    answer(true)
    await flushPromises()
    expect(writes(calls)[1].body).toEqual({ expected_revision: 3, password: null })
    expect(row(w, 'b115').get('[data-role="recycle"]').text()).toContain('没设')
  })

  it('回收站密码已经设过时改密码：带密码自己的版本号', async () => {
    const { w, calls } = setup([main], {
      'PUT /api/media/maintenance/recycle-passwords/b115': () =>
        ok(makeRecyclePassword({ binding_id: 'b115', configured: true, revision: 4 })),
    })
    await flushPromises()
    expect(row(w, 'b115').get('[data-action="recycle-set"]').text()).toBe('改密码')
    void row(w, 'b115').get('[data-action="recycle-set"]').trigger('click')
    await flushPromises()
    usePrompt().answer('new-pass')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 3, password: 'new-pass' })
  })

  it('版本冲突：重读列表，这一行写明请再操作一次', async () => {
    let reads = 0
    const { w } = setup([main], {
      [`GET ${ACCOUNTS}`]: () => ok(reads++ === 0 ? [main] : [{ ...main, revision: 9 }]),
      [`POST ${ACCOUNTS}/b115/verify`]: () => fail('REVISION_CONFLICT', '网盘账号已修改'),
    })
    await flushPromises()
    await row(w, 'b115').get('[data-action="verify"]').trigger('click')
    await flushPromises()
    expect(reads).toBe(2)
    expect(row(w, 'b115').get('[role="alert"]').text()).toContain('刚被别处改过，已经重新读取')
  })

  it('没收到结果：这一行可以用同一个请求再试', async () => {
    let attempt = 0
    const { w, calls } = setup([main], {
      [`POST ${ACCOUNTS}/b115/verify`]: () => {
        if (attempt++ === 0) throw new TypeError('Failed to fetch')
        return ok({ ...main, revision: 3 })
      },
    })
    await flushPromises()
    await row(w, 'b115').get('[data-action="verify"]').trigger('click')
    await flushPromises()
    expect(row(w, 'b115').text()).toContain('已经发出，但没收到结果')
    await row(w, 'b115').get('[data-action="resend"]').trigger('click')
    await flushPromises()
    const sent = writes(calls)
    expect(sent[1].key).toBe(sent[0].key)
    expect(row(w, 'b115').text()).not.toContain('已经发出，但没收到结果')
  })

  it('读不到账号：显示原因，可以重新读取', async () => {
    let reads = 0
    const { w } = setup([main], {
      [`GET ${ACCOUNTS}`]: () =>
        reads++ === 0 ? fail('MEDIA_RUNTIME_UNAVAILABLE', '媒体工作流尚未就绪', 503) : ok([main]),
    })
    await flushPromises()
    expect(w.text()).toContain('媒体工作流尚未就绪')
    await w.get('[data-action="reload"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-account="b115"]').exists()).toBe(true)
  })
})
