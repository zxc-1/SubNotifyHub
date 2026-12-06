// HDHive 面板：手动签到只更新显示，不制造「未保存」；签到结果分类展示。
// 「全部签到」是后台任务：POST 返回 202 和任务状态，面板每 2 秒查 /admin/api/hdhive/checkin/job，
// 重新打开面板接着显示；单账号签到仍然同步返回结果。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, type Pinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import HdhivePanel from '@/features/config/components/panels/HdhivePanel.vue'

vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }) }))

const toast = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  warn: vi.fn(),
}))
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const RUN = 'POST /admin/api/hdhive/checkin/run'
const JOB = 'GET /admin/api/hdhive/checkin/job'

interface Reply {
  status?: number
  body: unknown
}
type Handler = (body: Record<string, unknown>) => Reply | Promise<Reply>

const routes = new Map<string, Handler>()
const requests: Array<{ key: string; body: Record<string, unknown> }> = []
const unexpected: string[] = []

// 每次请求现做一个 Response：同一个 Response 的 body 只能读一次。
const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
  const method = String(init?.method ?? 'GET').toUpperCase()
  const key = `${method} ${new URL(String(input), 'http://localhost').pathname}`
  const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {}
  requests.push({ key, body })
  const handler = routes.get(key)
  if (!handler) {
    unexpected.push(key)
    return new Response('not mocked', { status: 599 })
  }
  const reply = await handler(body)
  return new Response(JSON.stringify(reply.body), {
    status: reply.status ?? 200,
    headers: { 'Content-Type': 'application/json' },
  })
})
function route(key: string, handler: Handler): void {
  routes.set(key, handler)
}

function ok(data: unknown, status = 200): Reply {
  return { status, body: { success: true, data } }
}

// 后端在另一轮签到没结束时回 409（admin/routes_hdhive.py _BUSY_DETAIL）
const BUSY: Reply = {
  status: 409,
  body: {
    success: false,
    data: null,
    error: { code: 'HTTP_ERROR', message: '签到正在进行，请等这一轮结束后再试' },
  },
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

const ALICE = { username: 'alice', remark: '主号', has_password: true }
const BOB = { username: 'bob', remark: '备号', has_password: true }

// 后台签到任务的状态（admin/routes_hdhive.py _CheckinJob.snapshot）
function job(overrides: Record<string, unknown> = {}) {
  return {
    id: 'job-1',
    status: 'running',
    started_at: '2026-10-30T09:00:00',
    finished_at: '',
    total: 2,
    done: 0,
    results: [],
    detail: '',
    ...overrides,
  }
}

const mounted = new Set<VueWrapper>()
const stores = new Set<{ dispose: () => void }>()

// 传入同一个 pinia 再挂一次 = 用户切走又切回 HDHive 面板（store 还在，面板是新的）。
async function mountPanel(opts: { pinia?: Pinia; accounts?: Array<Record<string, unknown>> } = {}) {
  const pinia = opts.pinia ?? createPinia()
  const wrapper = mount(HdhivePanel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  }) as VueWrapper
  mounted.add(wrapper)
  const store = useConfigStore(pinia)
  stores.add(store)
  if (!opts.pinia) {
    const accounts = opts.accounts ?? [ALICE]
    store.original.hdhive_accounts = accounts
    store.current.hdhive_accounts = accounts.slice()
    store.original.hdhive_checkin_enabled = false
    store.current.hdhive_checkin_enabled = false
  }
  await flushPromises()
  return { wrapper, store, pinia }
}

function unmountPanel(wrapper: VueWrapper): void {
  wrapper.unmount()
  mounted.delete(wrapper)
}

function card(wrapper: VueWrapper, username: string) {
  return wrapper.get(`.hdhive-acc[data-username="${username}"]`)
}

function allButton(wrapper: VueWrapper) {
  return wrapper.get('[data-action="hdhive-run-checkin-all"]')
}

function oneButton(wrapper: VueWrapper, username: string) {
  return wrapper.get(`[data-action="hdhive-run-checkin-one"][data-username="${username}"]`)
}

beforeEach(() => {
  localStorage.clear()
  routes.clear()
  requests.length = 0
  unexpected.length = 0
  fetchMock.mockClear()
  Object.values(toast).forEach((fn) => fn.mockClear())
  vi.stubGlobal('fetch', fetchMock)
  route(JOB, () => ok({ job: null }))
  // 面板会问原生媒体后端在不在（资源搜索卡片）；这里按没部署，卡片不出现
  route('GET /api/media/capabilities', () => ({
    status: 404,
    body: { success: false, error: { code: 'NOT_FOUND', message: 'Not Found' } },
  }))
})

afterEach(() => {
  mounted.forEach((w) => w.unmount())
  mounted.clear()
  stores.forEach((s) => s.dispose())
  stores.clear()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  expect(unexpected).toEqual([])
})
describe('HdhivePanel manual check-in', () => {
  function replyForAlice(result: Record<string, unknown>) {
    route(RUN, () => ok({ results: [{ username: 'alice', ...result }] }))
  }

  async function runCheckinForAlice(wrapper: VueWrapper) {
    await oneButton(wrapper, 'alice').trigger('click')
    await flushPromises()
  }

  it('shows the result on the card without marking the config as unsaved', async () => {
    replyForAlice({ ok: true, kind: 'success', message: '签到成功，获得 8 积分', points: 8 })
    const { wrapper, store } = await mountPanel()

    await runCheckinForAlice(wrapper)

    expect(requests.find((r) => r.key === RUN)?.body).toEqual({ username: 'alice' })
    expect(store.isDirty).toBe(false)
    expect(card(wrapper, 'alice').text()).toContain('签到成功')
    expect(card(wrapper, 'alice').text()).toContain('8')
  })

  it('keeps an unrelated unsaved edit dirty after a check-in', async () => {
    replyForAlice({ ok: true, kind: 'already', message: '今日已签到' })
    const { wrapper, store } = await mountPanel()
    store.setField('hdhive_checkin_enabled', true)

    await runCheckinForAlice(wrapper)

    expect(store.dirtyKeys).toEqual(['hdhive_checkin_enabled'])
  })

  it('labels challenge_required as needing manual verification', async () => {
    replyForAlice({
      ok: false,
      kind: 'challenge_required',
      message: 'HDHive 需要完成人机验证',
      description: 'HDHive 已触发安全风控，请完成人机验证或等待风控解除后重试。',
    })
    const { wrapper } = await mountPanel()

    await runCheckinForAlice(wrapper)

    expect(card(wrapper, 'alice').text()).toContain('需人工验证')
  })

  it('另一轮签到没结束时点单账号（409）：提示原因，不当成失败，并显示那一轮的进度', async () => {
    route(RUN, () => BUSY)
    const { wrapper } = await mountPanel()

    // 占着锁的是别处发起的「全部签到」
    route(JOB, () => ok({ job: job({ id: 'job-other', total: 1 }) }))
    await runCheckinForAlice(wrapper)

    expect(toast.warn).toHaveBeenCalledWith('签到正在进行，请等这一轮结束后再试')
    expect(toast.error).not.toHaveBeenCalled()
    expect(allButton(wrapper).text()).toContain('签到中 0/1')
  })

  it('单账号签到没结束时，「全部立即签到」不能点', async () => {
    const pending = deferred<Reply>()
    route(RUN, () => pending.promise)
    const { wrapper } = await mountPanel()

    await oneButton(wrapper, 'alice').trigger('click')
    await flushPromises()
    expect(allButton(wrapper).attributes('disabled')).toBeDefined()

    pending.resolve(ok({ results: [{ username: 'alice', ok: true, kind: 'success' }] }))
    await flushPromises()
    expect(allButton(wrapper).attributes('disabled')).toBeUndefined()
  })
})
describe('HdhivePanel 全部签到（后台任务）', () => {
  const TWO = [ALICE, BOB]
  const ALICE_OK = { username: 'alice', ok: true, kind: 'success', message: '签到成功', points: 8 }
  const BOB_OK = { username: 'bob', ok: true, kind: 'already', message: '今日已签到' }
  const BOB_FAIL = {
    username: 'bob',
    ok: false,
    kind: 'failed',
    message: '登录失败',
    description: '密码错误',
  }
  const BAD_GATEWAY: Reply = {
    status: 502,
    body: { success: false, data: null, error: { code: 'HTTP_ERROR', message: '网关错误' } },
  }

  // 服务端此刻的任务状态；面板轮询时拿到的就是它
  let current: Record<string, unknown> | null = null

  function progress(overrides: Record<string, unknown>): void {
    current = job(overrides)
  }

  async function startAll(wrapper: VueWrapper) {
    await allButton(wrapper).trigger('click')
    await flushPromises()
  }

  async function nextPoll() {
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
  }

  function jobPolls(): number {
    return requests.filter((r) => r.key === JOB).length
  }

  beforeEach(() => {
    vi.useFakeTimers()
    current = null
    route(JOB, () => ok({ job: current }))
    // 刚发起时后端还没数完账号，total 是 0
    route(RUN, () => {
      current = job({ total: 0 })
      return ok({ job: current }, 202)
    })
  })
  it('点了马上返回，按钮显示进度，签完弹一次汇总并停止轮询', async () => {
    const { wrapper } = await mountPanel({ accounts: TWO })

    await startAll(wrapper)
    expect(requests.find((r) => r.key === RUN)?.body).toEqual({ scope: 'all' })
    expect(allButton(wrapper).text()).toContain('签到中…')
    expect(allButton(wrapper).text()).not.toContain('0/0')
    expect(allButton(wrapper).attributes('disabled')).toBeDefined()
    expect(oneButton(wrapper, 'alice').attributes('disabled')).toBeDefined()

    progress({ done: 1, results: [ALICE_OK] })
    await nextPoll()
    expect(allButton(wrapper).text()).toContain('签到中 1/2')
    expect(card(wrapper, 'alice').text()).toContain('签到成功')
    expect(toast.success).not.toHaveBeenCalled()

    progress({ status: 'done', done: 2, results: [ALICE_OK, BOB_FAIL] })
    await nextPoll()
    expect(card(wrapper, 'bob').text()).toContain('签到失败')
    expect(toast.warn).toHaveBeenCalledTimes(1)
    expect(toast.warn).toHaveBeenCalledWith('签到完成：成功 1，失败 1')
    expect(allButton(wrapper).text()).toContain('全部立即签到')
    expect(allButton(wrapper).attributes('disabled')).toBeUndefined()
    expect(oneButton(wrapper, 'alice').attributes('disabled')).toBeUndefined()

    const polls = jobPolls()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(jobPolls()).toBe(polls)
  })

  it('切走再切回来，接着显示正在跑的这一轮', async () => {
    const first = await mountPanel({ accounts: TWO })
    await startAll(first.wrapper)
    unmountPanel(first.wrapper)

    // 面板关着时不轮询
    const polls = jobPolls()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(jobPolls()).toBe(polls)

    progress({ done: 1, results: [ALICE_OK] })
    const { wrapper } = await mountPanel({ pinia: first.pinia })
    expect(allButton(wrapper).text()).toContain('签到中 1/2')
    expect(card(wrapper, 'alice').text()).toContain('签到成功')

    progress({ status: 'done', done: 2, results: [ALICE_OK, BOB_OK] })
    await nextPoll()
    expect(toast.success).toHaveBeenCalledWith('签到完成：成功 2')
    expect(allButton(wrapper).text()).toContain('全部立即签到')
  })
  it('面板关着时签完了，切回来补上结果和汇总，只弹一次', async () => {
    const first = await mountPanel({ accounts: TWO })
    await startAll(first.wrapper)
    unmountPanel(first.wrapper)

    progress({ status: 'done', done: 2, results: [ALICE_OK, BOB_FAIL] })
    const second = await mountPanel({ pinia: first.pinia })
    expect(card(second.wrapper, 'bob').text()).toContain('签到失败')
    expect(toast.warn).toHaveBeenCalledWith('签到完成：成功 1，失败 1')
    unmountPanel(second.wrapper)

    await mountPanel({ pinia: first.pinia })
    expect(toast.warn).toHaveBeenCalledTimes(1)
  })

  it('服务端找不到这一轮了（比如重启过），提示以卡片上的上次签到为准', async () => {
    const { wrapper } = await mountPanel({ accounts: TWO })
    await startAll(wrapper)

    current = null
    await nextPoll()
    expect(toast.warn).toHaveBeenCalledTimes(1)
    expect(toast.warn.mock.calls[0]?.[0]).toContain('上次签到')
    expect(allButton(wrapper).attributes('disabled')).toBeUndefined()

    const polls = jobPolls()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(jobPolls()).toBe(polls)
  })

  it('另一轮签到没结束（409）：提示原因，并显示那一轮的进度', async () => {
    route(RUN, () => BUSY)
    const { wrapper } = await mountPanel({ accounts: TWO })

    progress({ id: 'job-other' })
    await startAll(wrapper)
    expect(toast.warn).toHaveBeenCalledWith('签到正在进行，请等这一轮结束后再试')
    expect(toast.error).not.toHaveBeenCalled()
    expect(allButton(wrapper).text()).toContain('签到中 0/2')
  })
  it('打开面板时已经结束、又不是这里发起的那一轮：不覆盖卡片、不弹提示', async () => {
    current = job({ id: 'job-old', status: 'done', done: 1, results: [BOB_FAIL] })
    const { wrapper } = await mountPanel({ accounts: TWO })

    expect(card(wrapper, 'bob').text()).toContain('还没有签到记录')
    expect(toast.success).not.toHaveBeenCalled()
    expect(toast.warn).not.toHaveBeenCalled()
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('打开面板时正在跑的那一轮（比如刷新过页面）：接着显示，签完弹汇总', async () => {
    current = job({ id: 'job-running', done: 1, results: [ALICE_OK] })
    const { wrapper } = await mountPanel({ accounts: TWO })
    expect(allButton(wrapper).text()).toContain('签到中 1/2')

    progress({ id: 'job-running', status: 'done', done: 2, results: [ALICE_OK, BOB_OK] })
    await nextPoll()
    expect(toast.success).toHaveBeenCalledWith('签到完成：成功 2')
  })

  it('点了之后马上切走，切回来照样接上这一轮', async () => {
    const pending = deferred<Reply>()
    route(RUN, () => pending.promise)
    const first = await mountPanel({ accounts: TWO })
    await allButton(first.wrapper).trigger('click')
    unmountPanel(first.wrapper)

    current = job()
    pending.resolve(ok({ job: current }, 202))
    await flushPromises()
    const polls = jobPolls()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(jobPolls()).toBe(polls)

    progress({ status: 'done', done: 2, results: [ALICE_OK, BOB_OK] })
    await mountPanel({ pinia: first.pinia })
    expect(toast.success).toHaveBeenCalledWith('签到完成：成功 2')
  })
  it('这一轮失败了：弹错误原因，已签完的账号照样更新', async () => {
    const { wrapper } = await mountPanel({ accounts: TWO })
    await startAll(wrapper)

    progress({ status: 'failed', done: 1, results: [ALICE_OK], detail: '签到异常：RuntimeError' })
    await nextPoll()
    expect(toast.error).toHaveBeenCalledWith('全部签到失败：签到异常：RuntimeError')
    expect(card(wrapper, 'alice').text()).toContain('签到成功')
    expect(allButton(wrapper).attributes('disabled')).toBeUndefined()
  })

  it('查进度连续失败只提示一次，恢复后接着显示', async () => {
    const { wrapper } = await mountPanel({ accounts: TWO })
    await startAll(wrapper)

    route(JOB, () => BAD_GATEWAY)
    for (let i = 0; i < 4; i += 1) await nextPoll()
    expect(toast.warn).toHaveBeenCalledTimes(1)
    expect(allButton(wrapper).attributes('disabled')).toBeDefined()

    route(JOB, () => ok({ job: current }))
    progress({ status: 'done', done: 2, results: [ALICE_OK, BOB_OK] })
    await nextPoll()
    expect(toast.success).toHaveBeenCalledWith('签到完成：成功 2')
    expect(toast.warn).toHaveBeenCalledTimes(1)
  })

  it('打开面板时的查询比点击回来得晚：不把刚发起的这一轮当成丢了', async () => {
    const slow = deferred<Reply>()
    route(JOB, () => slow.promise)
    const { wrapper } = await mountPanel({ accounts: TWO })
    route(JOB, () => ok({ job: current }))

    await startAll(wrapper)
    slow.resolve(ok({ job: null }))
    await flushPromises()

    expect(toast.warn).not.toHaveBeenCalled()
    expect(allButton(wrapper).attributes('disabled')).toBeDefined()
  })

  it('打开面板时查不到进度、也没有在跟的任务：不重试、不提示', async () => {
    route(JOB, () => BAD_GATEWAY)
    await mountPanel({ accounts: TWO })

    await vi.advanceTimersByTimeAsync(10_000)
    expect(jobPolls()).toBe(1)
    expect(toast.warn).not.toHaveBeenCalled()
  })

  it('排在定时签到后面（waiting）：按钮说明在等，照样轮询，轮到后接着显示进度', async () => {
    const { wrapper } = await mountPanel({ accounts: TWO })
    await startAll(wrapper)

    progress({ status: 'waiting' })
    await nextPoll()
    expect(allButton(wrapper).text()).toContain('等定时签到结束')
    expect(allButton(wrapper).attributes('disabled')).toBeDefined()
    expect(oneButton(wrapper, 'alice').attributes('disabled')).toBeDefined()

    progress({ done: 1, results: [ALICE_OK] })
    await nextPoll()
    expect(allButton(wrapper).text()).toContain('签到中 1/2')

    progress({ status: 'done', done: 2, results: [ALICE_OK, BOB_OK] })
    await nextPoll()
    expect(toast.success).toHaveBeenCalledWith('签到完成：成功 2')
  })

  it('服务重启打断了这一轮（interrupted）：说清停在哪，已签完的账号照样更新', async () => {
    const { wrapper } = await mountPanel({ accounts: TWO })
    await startAll(wrapper)

    const detail = '签到被中断（服务重启），已处理 1/2 个账号；没签到的账号再点一次「全部立即签到」'
    progress({ status: 'interrupted', done: 1, results: [ALICE_OK], detail })
    await nextPoll()
    expect(toast.warn).toHaveBeenCalledTimes(1)
    expect(toast.warn).toHaveBeenCalledWith(`全部签到没跑完：${detail}`)
    expect(toast.error).not.toHaveBeenCalled()
    expect(card(wrapper, 'alice').text()).toContain('签到成功')
    expect(allButton(wrapper).attributes('disabled')).toBeUndefined()

    const polls = jobPolls()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(jobPolls()).toBe(polls)
  })
})

// 时间窗口不是 FieldInput，面板自己把校验登记到 store：改过之后还有错，「保存」就禁用。
describe('HdhivePanel 签到调度的校验', () => {
  async function mountSchedule(values: Record<string, unknown>) {
    const { wrapper, store } = await mountPanel()
    Object.assign(store.original, values)
    Object.assign(store.current, values)
    await flushPromises()
    return { wrapper, store }
  }

  const RANDOM = {
    hdhive_checkin_schedule_mode: 'random',
    hdhive_checkin_random_window_start: '08:00',
    hdhive_checkin_random_window_end: '22:00',
    hdhive_checkin_cron: '',
  }

  it('开始时间不早于结束时间：算一项要先改', async () => {
    const { wrapper, store } = await mountSchedule(RANDOM)
    await wrapper.get('#hdhive_checkin_random_window_start').setValue('23:00')

    expect(store.fieldIssues.map((i) => i.text)).toEqual([
      '「HDHive」里的「时间窗口」：开始时间必须早于结束时间，不支持跨午夜',
    ])
  })

  it('清空了一端：两端都要填', async () => {
    const { wrapper, store } = await mountSchedule(RANDOM)
    await wrapper.get('#hdhive_checkin_random_window_end').setValue('')

    expect(store.fieldIssues.map((i) => [i.id, i.message])).toEqual([
      ['hdhive_checkin_random_window_end', '开始和结束时间都要填'],
    ])
  })

  it('改成 Cron 后窗口输入框不显示了，改坏的窗口照样要先改（后端不管调度方式都校验）', async () => {
    const { wrapper, store } = await mountSchedule(RANDOM)
    await wrapper.get('#hdhive_checkin_random_window_start').setValue('23:00')
    store.setField('hdhive_checkin_schedule_mode', 'cron')
    await flushPromises()

    expect(wrapper.find('#hdhive_checkin_random_window_start').exists()).toBe(false)
    expect(store.fieldIssues.map((i) => i.label)).toEqual(['时间窗口'])
  })

  it('Cron 段数不对：算一项要先改', async () => {
    const { wrapper, store } = await mountSchedule({
      ...RANDOM,
      hdhive_checkin_schedule_mode: 'cron',
    })
    await wrapper.get('#hdhive_checkin_cron').setValue('5 9 *')

    expect(store.fieldIssues.map((i) => i.text)).toEqual([
      '「HDHive」里的「Cron 表达式」：需要 5 段（分 时 日 月 周），现在是 3 段',
    ])
  })

  it('面板关了之后值又变了（导入、恢复原值）：按现在的值校验，不沿用关之前的结果', async () => {
    const { wrapper, store } = await mountSchedule(RANDOM)
    await wrapper.get('#hdhive_checkin_random_window_start').setValue('23:00')
    store.setField('hdhive_checkin_schedule_mode', 'cron')
    await flushPromises()
    await wrapper.get('#hdhive_checkin_cron').setValue('5 9 *')
    expect(store.fieldIssues.map((i) => i.label).sort()).toEqual(['Cron 表达式', '时间窗口'])
    unmountPanel(wrapper)

    store.setField('hdhive_checkin_cron', '0 8 * * *')
    store.setField('hdhive_checkin_random_window_start', '09:00')

    expect(store.isDirty).toBe(true)
    expect(store.fieldIssues).toEqual([])
  })

  it('恢复原值把同一项校验里的两端都恢复', async () => {
    const { wrapper, store } = await mountSchedule(RANDOM)
    await wrapper.get('#hdhive_checkin_random_window_start').setValue('23:00')
    await wrapper.get('#hdhive_checkin_random_window_end').setValue('21:00')
    const [issue] = store.fieldIssues

    store.revertFields(issue!.ids)

    expect(store.current.hdhive_checkin_random_window_start).toBe('08:00')
    expect(store.current.hdhive_checkin_random_window_end).toBe('22:00')
    expect(store.fieldIssues).toEqual([])
    expect(store.isDirty).toBe(false)
  })
})
