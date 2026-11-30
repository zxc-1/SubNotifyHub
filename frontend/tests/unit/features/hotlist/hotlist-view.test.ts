// 热榜订阅展示模型：规则 chip、会话名、抓取状态、补抓范围与结果、规则表单合并、默认规则差异、榜单分组。
// 口径见 hotlistView.ts 顶部注释与方案 §7.3（没有热榜推送，规则决定哪些条目会自动建订阅）。
import { describe, expect, it } from 'vitest'
import {
  addResultToast,
  backfillLabel,
  backfillToast,
  resumeToast,
  chatLabel,
  fetchError,
  fetchState,
  filterSubRows,
  groupBuiltins,
  isPaused,
  keptRuleTags,
  listKind,
  newSubscriptionFilters,
  pollIntervalText,
  ratingInfo,
  ruleDiff,
  ruleTags,
  rulesPatch,
  scanWindow,
  subKindOptions,
  subStatusCounts,
  subscriptionTags,
  hotlistTimestamp,
  pendingReason,
  ruleValidationErrors,
  type RuleTag,
  type SubRow,
} from '@/features/hotlist/hotlistView'
import type { AutoRules, Subscription } from '@/features/hotlist/api'
import { formatDateTime } from '@/utils/format'

const text = (t: RuleTag) => [t.label, t.value, t.suffix].filter(Boolean).join(' ')
const sub = (filters: Record<string, unknown>) => ({ chat_id: 1, list_key: 'movie_top250', filters }) as Subscription

describe('ruleTags', () => {
  it('明确不限不把旧 top_n 显示或比较成有效限制，缺少新字段才兼容旧 top_n', () => {
    expect(ruleTags({ auto_top_n: null }, { topN: 50 }).some(tag => tag.label === '前')).toBe(false)
    expect(ruleTags({}, { topN: 50 }).some(tag => tag.value === '50')).toBe(true)
    expect(ruleDiff(sub({ top_n: 50, auto_rules: { auto_top_n: null } }), {})).toEqual([])
  })

  it('UTC秒、毫秒与ISO时间按项目本地时间格式显示；未知时间不伪造记录', () => {
    const iso = '2026-11-21T10:00:00Z'
    const ms = Date.parse(iso)
    expect(hotlistTimestamp(ms / 1000)).toBe(formatDateTime(iso))
    expect(hotlistTimestamp(ms)).toBe(formatDateTime(iso))
    expect(hotlistTimestamp(iso)).toBe(formatDateTime(iso))
    expect(hotlistTimestamp(null)).toBe('—')
  })

  it('未知待处理原因保持未确认语义，风控和订阅结果待核对用用户语言显示', () => {
    expect(pendingReason()).toContain('暂时无法判断')
    expect(pendingReason('metadata:captcha')).toContain('限制访问')
    expect(pendingReason('create_uncertain')).toContain('尚未确认')
    expect(pendingReason('create_budget_exhausted')).toContain('人工核对')
    expect(pendingReason('unresolved')).not.toContain('unresolved')
  })

  it.each([
    { min_rating: Number.NaN }, { min_rating: Infinity }, { min_rating: -1 },
    { auto_top_n: 0 }, { auto_top_n: 1.5 }, { year_min: 10000 },
    { min_rating: ' ' }, { kw_white: ['Straße'], kw_black: ['STRASSE'] },
  ])('后端拒绝的规则在保存前可见校验错误：%j', rules => {
    expect(ruleValidationErrors(rules as AutoRules).length).toBeGreaterThan(0)
  })

  it('保留后端合法边界：0和10评分、1和100名次、1至9999年且区间相等', () => {
    expect(ruleValidationErrors({ min_rating: 0, auto_top_n: 1, year_min: 1, year_max: 1 })).toEqual([])
    expect(ruleValidationErrors({ min_rating: 10, auto_top_n: 100, year_min: 9999, year_max: 9999 })).toEqual([])
  })

  it('补抓只有待补字段时不能显示为成功或无符合条目', () => {
    expect(backfillToast({ fetched: 1, created_ok: 0, metadata_pending: 1 })).toEqual({ tone: 'warn', text: '第 1–1 名：待补资料 1 个，符合条件后由后续轮询尝试' })
    expect(backfillToast({ fetched: 3, already_subscribed: 1, rule_rejected: 1, metadata_pending: 1 }).text).toContain('不符合规则 1 个')
    expect(backfillToast({ fetched: 3, already_subscribed: 1, rule_rejected: 1, metadata_pending: 1 }).text).toContain('之前已建过 1 个')
  })

  it('按后端真实规则逐项列出：评分 / 拦截无评分 / 前 N 名 / 类型 / 年份 / 标题关键词 / 类型标签', () => {
    const tags = ruleTags({
      min_rating: 7,
      block_unrated: true,
      auto_top_n: 20,
      media: 'movie',
      year_min: 2020,
      year_max: 2026,
      kw_white: ['科幻', '悬疑', '犯罪', '灾难'],
      kw_black: ['恐怖'],
      tag_black: ['纪录片'],
    })
    expect(tags.map(text)).toEqual([
      '评分 ≥ 7',
      '拦截无评分',
      '前 20 名',
      '仅电影',
      '2020–2026 年',
      '标题含 科幻 / 悬疑 / 犯罪 等 4 个',
      '标题不含 恐怖',
      '类型不含 纪录片',
    ])
    expect(tags.find((t) => t.label === '标题含')?.title).toBe('科幻 / 悬疑 / 犯罪 / 灾难')
  })

  it('「拦截无评分」只在设了最低评分时生效；年份只设一头时写「及以后 / 及以前」', () => {
    expect(ruleTags({ block_unrated: true, year_min: 2020 }).map(text)).toEqual(['2020 年及以后'])
    expect(ruleTags({ year_max: 2024 }).map(text)).toEqual(['2024 年及以前'])
  })

  it('没有任何规则：写明新上榜条目都会建订阅；后端补的空数组不算规则', () => {
    const tags = ruleTags({ kw_white: [], kw_black: [], tag_white: [], tag_black: [] })
    expect(tags).toHaveLength(1)
    expect(tags[0]).toMatchObject({ none: true })
    expect(text(tags[0])).toContain('新上榜条目都会建订阅')
  })

  it('旧的 top_n 在 auto_top_n 为空时兜底生效（rules.py _parse_auto_top_n）', () => {
    expect(ruleTags({}, { topN: 10 }).map(text)).toEqual(['前 10 名'])
    expect(ruleTags({ auto_top_n: 5 }, { topN: 10 }).map(text)).toEqual(['前 5 名'])
  })

  it('「详情缺失时放行」只在有类型 / 年份 / 类型标签规则时出现', () => {
    expect(ruleTags({ media: 'tv', strict_meta: false }).map(text)).toEqual(['仅剧集', '详情缺失时放行'])
    expect(ruleTags({ min_rating: 8, strict_meta: false }).map(text)).toEqual(['评分 ≥ 8'])
  })

  it('地区后端不读：标「不生效」，不算有效规则', () => {
    const tags = ruleTags({ region: 'us' })
    expect(tags[0].none).toBe(true)
    expect(tags[1]).toMatchObject({ label: '地区', value: '美国', off: true })
  })
})

describe('subscriptionTags', () => {
  it('暂停是订阅状态（卡片头部和提示条显示），不再作为「不生效」的规则 chip', () => {
    const tags = subscriptionTags(sub({ notify_new_items: false, auto_rules: { min_rating: 9 } }))
    expect(tags.map(text)).toEqual(['评分 ≥ 9'])
  })
})

describe('isPaused', () => {
  it('以后端算好的 paused 为准；旧数据没有 paused 时按 notify_new_items → notify_new → notify 回退', () => {
    expect(isPaused({ ...sub({ notify_new_items: true }), paused: true })).toBe(true)
    expect(isPaused({ ...sub({ notify_new_items: false }), paused: false })).toBe(false)
    expect(isPaused(sub({ notify_new_items: false }))).toBe(true)
    expect(isPaused(sub({ notify_new: false }))).toBe(true)
    expect(isPaused(sub({ notify: false }))).toBe(true)
    expect(isPaused(sub({ notify_new: false, notify_new_items: true }))).toBe(false)
    expect(isPaused(sub({}))).toBe(false)
  })
})

describe('chatLabel', () => {
  it('默认会话 / 群组 / 私聊，完整 Chat ID 放进 title', () => {
    expect(chatLabel(5209384716, '5209384716')).toEqual({ text: '默认会话', title: 'Chat ID 5209384716' })
    expect(chatLabel(-1001873452901, 5209384716)).toEqual({ text: '群组 ···2901', title: 'Chat ID -1001873452901' })
    expect(chatLabel(777123, 5209384716).text).toBe('私聊 ···7123')
  })
})

describe('fetchState / fetchError', () => {
  it('从未成功也没失败过为等待首次抓取；失败时间晚于成功时间为失败', () => {
    expect(fetchState(undefined)).toBe('pending')
    expect(fetchState({ last_success_ts: 0, last_error_ts: 0 })).toBe('pending')
    expect(fetchState({ last_success_ts: 100, last_error_ts: 50 })).toBe('ok')
    expect(fetchState({ last_success_ts: 100, last_error_ts: 200 })).toBe('error')
  })

  it('失败原因翻译成人话，过长的明细截断，完整内容另给', () => {
    const detail = `HTTP 403 Forbidden: ${'x'.repeat(200)}`
    const e = fetchError({ last_success_ts: 1, last_error_ts: 2, last_error_reason: 'fetch_exception', last_error_detail: detail })
    expect(e?.reason).toBe('请求出错')
    expect(e?.detail.length).toBeLessThanOrEqual(81)
    expect(e?.full).toBe(detail)
    expect(fetchError({ last_success_ts: 1, last_error_ts: 2, last_error_reason: 'empty_parse' })?.reason).toBe('没有解析到条目')
    expect(fetchError({ last_success_ts: 3, last_error_ts: 2, last_error_reason: 'fetch_exception' })).toBeNull()
  })
})

describe('pollIntervalText', () => {
  it('按秒数写成「约每 N 分钟 / 小时」', () => {
    expect(pollIntervalText(3600)).toBe('约每小时')
    expect(pollIntervalText(7200)).toBe('约每 2 小时')
    expect(pollIntervalText(5400)).toBe('约每 1.5 小时')
    expect(pollIntervalText(900)).toBe('约每 15 分钟')
  })
})

describe('backfillLabel / backfillToast', () => {
  it('按游标和页大小写出下一页的名次范围（页大小与后端一样夹在 1–100）', () => {
    expect(backfillLabel(sub({}))).toBe('补抓第 1–20 名')
    expect(backfillLabel(sub({ backfill_cursor: 40, page_size: 20 }))).toBe('补抓第 41–60 名')
    expect(backfillLabel(sub({ backfill_cursor: 10, page_size: 500 }))).toBe('补抓第 11–110 名')
  })

  it('结果：成功 / 失败 / 不符合规则各几个；有失败时提醒；到榜单末尾单独说', () => {
    expect(backfillToast({ start: 20, fetched: 20, created_ok: 3, created_fail: 0, skipped: 17 })).toEqual({
      tone: 'success',
      text: '第 21–40 名：订阅成功 3 个，不符合规则 17 个',
    })
    expect(backfillToast({ start: 0, fetched: 20, created_ok: 1, created_fail: 2, skipped: 0 }).tone).toBe('warn')
    expect(backfillToast({ start: 0, fetched: 20, created_ok: 0, created_fail: 0, skipped: 0 }).text).toBe('第 1–20 名：没有符合规则的条目')
    expect(backfillToast({ empty: true, start: 240, count: 0 })).toEqual({ tone: 'info', text: '第 240 名之后没有条目了，已到榜单末尾' })
  })

  it('之前已建过的单独计数，不算成「不符合规则」；全都建过时直说', () => {
    expect(backfillToast({ start: 0, fetched: 4, created_ok: 1, created_fail: 0, skipped: 0, already: 3 }).text).toBe('第 1–4 名：订阅成功 1 个，之前已建过 3 个')
    expect(backfillToast({ start: 0, fetched: 3, created_ok: 0, created_fail: 0, skipped: 0, already: 3 })).toEqual({ tone: 'success', text: '第 1–3 名：都已建过订阅' })
  })

  it('游标到底回到第 1 名时说明下次从头补抓、已建过的会跳过', () => {
    expect(backfillToast({ empty: true, wrapped: true, start: 40, next_cursor: 0 })).toEqual({
      tone: 'info',
      text: '第 40 名之后没有条目了，下次补抓从第 1 名重新开始，已建过订阅的会跳过',
    })
  })
})

describe('resumeToast', () => {
  it('暂停期间上榜、还没建订阅的有几个就说几个，并指向补抓；游标回退了要说从第 1 名起', () => {
    expect(resumeToast('电影榜', { backfill_reset: true, paused_pending: 2 })).toEqual({
      text: '已恢复「电影榜」。暂停期间上榜的 2 个还没建订阅，点「补抓」从第 1 名起按规则补上，已建过的会跳过',
      long: true,
    })
    expect(resumeToast('电影榜', { backfill_reset: false, paused_pending: 2 }).text).toContain('暂停期间上榜的 2 个还没建订阅')
    expect(resumeToast('电影榜', { backfill_reset: false, paused_pending: 2 }).text).not.toContain('从第 1 名起')
  })

  it('暂停期间没有漏掉的条目时只报恢复', () => {
    expect(resumeToast('电影榜', { backfill_reset: false, paused_pending: 0 })).toEqual({ text: '已恢复「电影榜」，下次检查起接着自动建订阅' })
    expect(resumeToast('电影榜', undefined)).toEqual({ text: '已恢复「电影榜」，下次检查起接着自动建订阅' })
  })
})

describe('rulesPatch / newSubscriptionFilters / scanWindow', () => {
  it('只覆盖表单管的字段，保留 TG 端设的类型标签和地区', () => {
    const patch = rulesPatch({ min_rating: 6, region: 'cn', tag_black: ['纪录片'], kw_white: ['旧词'] }, { min_rating: 8, kw_black: ['恐怖'] })
    expect(patch).toEqual({ auto_rules: { region: 'cn', tag_black: ['纪录片'], min_rating: 8, kw_black: ['恐怖'] }, top_n: null })
  })

  it('「只取前 N 名」同步写 top_n，改回全部时发 null 清掉旧值', () => {
    expect(rulesPatch({}, { auto_top_n: 20 }).top_n).toBe(20)
    expect(rulesPatch({ auto_top_n: 20 }, {}).top_n).toBeNull()
  })

  it('新订阅：有默认规则才带 filters，前 N 名同步写 top_n；扫描窗口不小于 20', () => {
    expect(newSubscriptionFilters({})).toBeUndefined()
    expect(newSubscriptionFilters({ kw_white: [], kw_black: [] })).toBeUndefined()
    expect(newSubscriptionFilters({ min_rating: 7.5 })).toEqual({ auto_rules: { min_rating: 7.5 }, notify_new_items: true })
    expect(newSubscriptionFilters({ min_rating: 7, auto_top_n: 50 })).toEqual({ auto_rules: { min_rating: 7, auto_top_n: 50 }, notify_new_items: true, top_n: 50 })
    expect(scanWindow({})).toBe(20)
    expect(scanWindow({ auto_top_n: 10 })).toBe(20)
    expect(scanWindow({ auto_top_n: 50 })).toBe(50)
  })

  it('扫描窗口按订阅自己的 page_size（TG 端可改），与后端一样夹在 1–100', () => {
    expect(scanWindow({ auto_top_n: 10 }, 50)).toBe(50)
    expect(scanWindow({ auto_top_n: 80 }, 50)).toBe(80)
    expect(scanWindow({}, 0)).toBe(20)
    expect(scanWindow({ auto_top_n: 300 }, 500)).toBe(100)
  })

})

describe('addResultToast', () => {
  it('普通新增只报成功；后端说已订阅过时如实说明原有进度和规则都保留', () => {
    expect(addResultToast(undefined, '订阅成功')).toEqual({ tone: 'success', text: '订阅成功' })
    expect(addResultToast({ already_subscribed: false, list_key: 'tv_hot' }, '添加成功')).toEqual({ tone: 'success', text: '添加成功' })
    const again = addResultToast({ already_subscribed: true, list_key: 'tv_hot' }, '订阅成功')
    expect(again.tone).toBe('info')
    expect(again.text).toContain('已经订阅过')
    expect(again.text).toContain('原有进度和规则都保留')
    expect(again.long).toBe(true)
  })

  it('带上当前前 N 名：附上这次处理的结果（长提示）；处理失败时订阅照样建好', () => {
    expect(addResultToast({ include_current: { start: 0, fetched: 10, created_ok: 3, created_fail: 0, skipped: 7 } }, '添加成功')).toEqual({
      tone: 'success',
      text: '添加成功 · 第 1–10 名：订阅成功 3 个，不符合规则 7 个',
      long: true,
    })
    expect(addResultToast({ include_current: { start: 0, fetched: 10, created_ok: 1, created_fail: 2, skipped: 7 } }, '添加成功').tone).toBe('warn')
    expect(addResultToast({ include_current: { empty: true, start: 0 } }, '添加成功')).toEqual({ tone: 'info', text: '添加成功 · 这个榜单现在没有条目', long: true })
    expect(addResultToast({ include_current: { error: '抓取榜单失败，请稍后重试' } }, '添加成功')).toEqual({
      tone: 'warn',
      text: '添加成功，但处理当前榜单没成功：抓取榜单失败，请稍后重试',
      long: true,
    })
  })
})

describe('ruleDiff / keptRuleTags', () => {
  it('逐项列出订阅规则与默认规则的差别；前 N 名按实际生效值比较', () => {
    const diff = ruleDiff(sub({ auto_rules: { min_rating: 6.5, media: 'tv', kw_black: ['恐怖', '惊悚'] }, top_n: 10 }), {
      min_rating: 7,
      auto_top_n: 20,
      kw_black: ['惊悚', '恐怖'],
    })
    expect(diff).toEqual([
      { label: '最低评分', from: '6.5', to: '7' },
      { label: '只取前 N 名', from: '前 10 名', to: '前 20 名' },
      { label: '类型', from: '仅剧集', to: '不限' },
    ])
  })

  it('一致时为空；类型标签、地区不归默认规则管，应用时保留', () => {
    const s = sub({ auto_rules: { min_rating: 7, tag_black: ['纪录片'], region: 'us' } })
    expect(ruleDiff(s, { min_rating: 7 })).toEqual([])
    expect(keptRuleTags(s).map(text)).toEqual(['类型不含 纪录片', '地区 美国'])
  })
})

describe('listKind / groupBuiltins / ratingInfo', () => {
  it('按 list_key 前缀分类；未知前缀归「豆瓣片单」', () => {
    expect(listKind('movie_weekly_best')).toMatchObject({ kind: 'movie', label: '电影' })
    expect(listKind('show_global_best_weekly')).toMatchObject({ kind: 'show', label: '综艺' })
    expect(listKind('subject_real_time_hotest')).toMatchObject({ kind: 'mixed', label: '综合' })
    expect(listKind('https://www.douban.com/doulist/123/')).toMatchObject({ kind: 'other', label: '豆瓣片单' })
  })

  it('发现榜单按电影 / 剧集 / 综艺 / 综合与图书分组，空组不出现，组内保持后端顺序', () => {
    const groups = groupBuiltins([
      { key: 'movie_real_time_hotest', title: 'a' },
      { key: 'tv_real_time_hotest', title: 'b' },
      { key: 'subject_real_time_hotest', title: 'c' },
      { key: 'movie_top250', title: 'd' },
      { key: 'book_top250', title: 'e' },
    ])
    expect(groups.map((g) => [g.label, g.items.map((b) => b.title).join('')])).toEqual([
      ['电影', 'ad'],
      ['剧集', 'b'],
      ['综合与图书', 'ce'],
    ])
  })

  it('评分 ≥8 金色、≥6.5 浅灰、其余暗灰；没有评分返回 null', () => {
    expect(ratingInfo(8.4)).toEqual({ text: '8.4', tone: 'is-hi' })
    expect(ratingInfo('6.5')).toEqual({ text: '6.5', tone: 'is-mid' })
    expect(ratingInfo(5.8)).toEqual({ text: '5.8', tone: '' })
    expect(ratingInfo(null)).toBeNull()
    expect(ratingInfo(0)).toBeNull()
  })
})

describe('我的订阅筛选', () => {
  const row = (title: string, list_key: string, state: SubRow['state'], chat_id = 1): SubRow => ({
    sub: { chat_id, list_key } as Subscription,
    title,
    state,
    kind: listKind(list_key).kind,
  })
  const rows: SubRow[] = [
    row('一周口碑电影榜', 'movie_weekly_best', 'ok'),
    row('豆瓣电影 Top250', 'movie_top250', 'error'),
    row('热门剧集', 'tv_hot', 'ok', 2),
    row('华语口碑剧集榜', 'tv_chinese_best_weekly', 'pending'),
    row('我的科幻片单', 'https://www.douban.com/doulist/123/', 'ok'),
  ]
  const titles = (out: SubRow[]) => out.map((r) => r.title)

  it('搜索不区分大小写，匹配标题或榜单 Key，首尾空白忽略', () => {
    expect(titles(filterSubRows(rows, { search: '口碑', status: '', kind: '' }))).toEqual(['一周口碑电影榜', '华语口碑剧集榜'])
    expect(titles(filterSubRows(rows, { search: '  TOP250 ', status: '', kind: '' }))).toEqual(['豆瓣电影 Top250'])
    expect(titles(filterSubRows(rows, { search: 'tv_hot', status: '', kind: '' }))).toEqual(['热门剧集'])
    expect(filterSubRows(rows, { search: '', status: '', kind: '' })).toHaveLength(5)
  })

  it('抓取状态、类型与搜索同时生效，保持原顺序', () => {
    expect(titles(filterSubRows(rows, { search: '', status: 'ok', kind: '' }))).toEqual(['一周口碑电影榜', '热门剧集', '我的科幻片单'])
    expect(titles(filterSubRows(rows, { search: '', status: 'ok', kind: 'tv' }))).toEqual(['热门剧集'])
    expect(titles(filterSubRows(rows, { search: '剧集', status: 'pending', kind: 'tv' }))).toEqual(['华语口碑剧集榜'])
    expect(filterSubRows(rows, { search: '剧集', status: 'error', kind: '' })).toEqual([])
  })

  it('状态计数只受搜索和类型影响，不受当前状态筛选影响', () => {
    expect(subStatusCounts(rows, { search: '', status: 'error', kind: '' })).toEqual({ all: 5, ok: 3, error: 1, pending: 1 })
    expect(subStatusCounts(rows, { search: '', status: 'ok', kind: 'tv' })).toEqual({ all: 2, ok: 1, error: 0, pending: 1 })
    expect(subStatusCounts(rows, { search: 'top250', status: '', kind: '' })).toEqual({ all: 1, ok: 0, error: 1, pending: 0 })
  })

  it('类型选项只列出现有订阅里有的类型，按电影、剧集、综艺、图书、综合、豆瓣片单排序', () => {
    expect(subKindOptions(rows)).toEqual([
      { value: 'movie', label: '电影' },
      { value: 'tv', label: '剧集' },
      { value: 'other', label: '豆瓣片单' },
    ])
    expect(subKindOptions([rows[2], rows[0]]).map((o) => o.value)).toEqual(['movie', 'tv'])
    expect(subKindOptions([])).toEqual([])
  })
})
