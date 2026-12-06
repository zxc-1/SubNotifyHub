<script setup lang="ts">
// features/config/components/panels/NotifierPanel.vue —— 通知器
// 一条通知依次经过：去重 → 队列 → 剧集聚合 → 渠道（notifier/notifier_factory.py、notifier/worker.py）。
// 主体就是这条流水线：四列，每列放这一环自己的设置；下面一张柱状图画出失败后每次重试前的真实等待。
// NOTIFIER_TYPES 后端是逗号分隔的 str：前端按列表编辑，提交时由 fieldRegistry 拼成字符串。
// 已注册的渠道只有 telegram 和 dummy；严格模式下含未注册渠道会让通知器重建失败，保存整体回滚。
// 原生媒体后端可用时死信箱上面多一张原生卡片：原生通知能不能发、测试推送。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTune from '../FieldTune.vue'
import CfgNote from '../CfgNote.vue'
import CfgHero from '../CfgHero.vue'
import BrandLogo from '@/components/BrandLogo.vue'
import SwitchTrack from '../SwitchTrack.vue'
import DeadletterInbox from '../DeadletterInbox.vue'
import NativeNotifyCard from '../native/NativeNotifyCard.vue'
import { useNativeGate } from '../native/useNativeGate'
import { useConfigStore } from '../../store'
import { formatSeconds } from '../../probe'
import { ICON } from '../../icons'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)
const native = useNativeGate()

const BELL_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>`

const CHANNELS = [
  { value: 'telegram', label: 'Telegram', desc: '发到 Telegram Bot 面板里配置的 Chat ID。' },
  { value: 'dummy', label: '演练渠道 dummy', desc: '不发送，只把正文写进 detail 日志。' },
]
const KNOWN = new Set(CHANNELS.map((c) => c.value))

const DEDUP_STRATEGIES = [
  { value: 'series', label: '按剧集', desc: '按剧集 + 季 + 集判断是否重复，只影响剧集单集。' },
  { value: 'path', label: '按路径', desc: '按文件或目录路径判断是否重复，只影响剧集单集。' },
]

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

function num(id: string, fallback: number): number {
  const v = current.value[id]
  if (v == null || v === '') return fallback
  const n = Number(v)
  return Number.isFinite(n) ? n : fallback
}

const types = computed<string[]>(() => {
  const v = current.value.notifier_notifier_types
  const list = Array.isArray(v) ? v : typeof v === 'string' ? v.split(',') : []
  return list
    .map((x) =>
      String(x ?? '')
        .trim()
        .toLowerCase(),
    )
    .filter(Boolean)
})
const unknownTypes = computed(() => types.value.filter((t) => !KNOWN.has(t)))
const multiChannel = computed(() => types.value.length >= 2)
const dryRun = computed(() => truthy(current.value.notifier_notifier_dry_run))

function toggleChannel(value: string): void {
  const next = types.value.includes(value)
    ? types.value.filter((t) => t !== value)
    : [...types.value, value]
  store.setField('notifier_notifier_types', next)
}

function removeType(value: string): void {
  store.setField(
    'notifier_notifier_types',
    types.value.filter((t) => t !== value),
  )
}

const ttl = computed(() => num('notifier_dedup_ttl', 600))
const aggWindow = computed(() => num('notifier_notifier_agg_window', 30))
const queueSize = computed(() => num('notifier_notifier_queue_size', 800))
const maxRetry = computed(() => num('notifier_notifier_max_retry', 3))
const backoffBase = computed(() => num('notifier_notifier_backoff_base', 2))
const backoffMax = computed(() => num('notifier_notifier_backoff_max', 60))
const jitter = computed(() => num('notifier_notifier_jitter', 0.1))
const jitterHint = computed(() => {
  const pct = Math.round(Math.min(Math.max(jitter.value, 0), 1) * 100)
  return pct > 0 ? `±${pct}% 随机浮动，避免一起重试。` : '0 不抖动，最多 0.5。'
})

// 每一列标题右侧的读数：数字和单位分开排。
function split(text: string): { n: string; u: string } {
  const m = text.match(/^([-\d.]+)\s*(.*)$/)
  return m ? { n: m[1], u: m[2] } : { n: text, u: '' }
}
const stages = computed(() => [
  {
    key: 'dedup',
    no: 1,
    title: '去重',
    value:
      ttl.value === 0
        ? { n: '关闭', u: '' }
        : ttl.value < 0
          ? { n: '永久', u: '' }
          : split(formatSeconds(ttl.value)),
  },
  { key: 'queue', no: 2, title: '队列', value: { n: String(queueSize.value), u: '条' } },
  {
    key: 'agg',
    no: 3,
    title: '剧集聚合',
    value: aggWindow.value > 0 ? split(formatSeconds(aggWindow.value)) : { n: '关闭', u: '' },
  },
  {
    key: 'channel',
    no: 4,
    title: '渠道',
    value: dryRun.value
      ? { n: '演练', u: '' }
      : types.value.length > 1
        ? { n: String(types.value.length), u: '个' }
        : { n: types.value[0] === 'dummy' ? 'dummy' : 'Telegram', u: '' },
  },
])

// 区间两端用同一个单位：上限到 60 秒就整体换成分钟。
function fmtRange(lo: number, hi: number): string {
  const inMinutes = hi >= 60
  const f = (s: number) => (inMinutes ? Math.round(s / 6) / 10 : Math.round(s * 10) / 10)
  const unit = inMinutes ? '分' : '秒'
  return f(lo) === f(hi) ? `${f(hi)} ${unit}` : `${f(lo)}–${f(hi)} ${unit}`
}

// 和 notifier 里 compute_backoff_seconds 一致：min(基数·2^(k−1), 封顶)，再 ±抖动后重新封顶。
const timeline = computed(() => {
  const n = Math.max(0, Math.min(Math.floor(maxRetry.value), 8))
  const cap = backoffMax.value > 0 ? backoffMax.value : null
  const jr = Math.min(Math.max(jitter.value, 0), 1)
  const out: Array<{ k: number; lo: number; hi: number; text: string }> = []
  for (let k = 1; k <= n; k++) {
    let b = backoffBase.value * 2 ** (k - 1)
    if (cap != null) b = Math.min(b, cap)
    const lo = Math.max(0, b * (1 - jr))
    let hi = b * (1 + jr)
    if (cap != null) hi = Math.min(hi, cap)
    out.push({
      k,
      lo: jr > 0 ? lo : b,
      hi: jr > 0 ? hi : b,
      text: jr > 0 ? fmtRange(lo, hi) : fmtRange(b, b),
    })
  }
  return out
})
const tallest = computed(() => Math.max(1, ...timeline.value.map((t) => t.hi)))

// 全部重试都失败时，从首次发送到写入死信最多等多久（按抖动上限算）。
const worstWait = computed(() => {
  const cap = backoffMax.value > 0 ? backoffMax.value : null
  const jr = Math.min(Math.max(jitter.value, 0), 1)
  let total = 0
  for (let k = 1; k <= Math.max(0, Math.floor(maxRetry.value)); k++) {
    let b = backoffBase.value * 2 ** (k - 1)
    if (cap != null) b = Math.min(b, cap)
    let hi = b * (1 + jr)
    if (cap != null) hi = Math.min(hi, cap)
    total += hi
  }
  return total
})

// 自检结果只用状态胶囊表达：链路已经按表单值列出渠道和队列，再列一遍「保存时」的值是重复信息；
// 表单改过之后胶囊会变成「配置已修改，需重新测试」。
async function onTest(): Promise<void> {
  const before = { ...store.services.notifier }
  store.setServiceState('notifier', { status: 'loading' })
  const t0 = performance.now()
  try {
    const data = await store.api.tests.notifier()
    const ms = performance.now() - t0
    const list = data?.configured_types ?? []
    const summary = list.length ? list.join(' + ') : 'telegram (默认)'
    store.setServiceState('notifier', { status: 'ok', latency_ms: ms, message: summary })
    toast.success(`通知器组装通过 · ${summary}${data?.dry_run ? '（演练模式）' : ''}`)
  } catch (err) {
    if (store.restoreIfTestCancelled('notifier', before, err)) return
    const msg = err instanceof Error ? err.message : '自检失败'
    store.setServiceState('notifier', { status: 'err', message: msg })
    toast.error(`通知器自检失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="notifier">
    <CfgHero
      :icon="BELL_ICON"
      title="通知器"
      subtitle="渠道 · 重试 · 聚合 · 去重"
      service="notifier"
      ok-text="自检通过"
      action-text="自检"
      action-title="读取已保存的配置，只确认渠道名已注册：不发送消息，也不验证能否送达"
      :action-busy="services.notifier?.status === 'loading'"
      @action="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section ntf-body">
        <CfgNote v-if="dryRun" tone="warn">
          演练模式已开启：主通知不会真正发出，正文写进 detail
          日志；去重、聚合、写入最近入库照常执行。
        </CfgNote>

        <div class="cfg-card ntf-pipe" :class="{ dry: dryRun }" aria-label="一条通知经过的四个环节">
          <div v-for="st in stages" :key="st.key" class="ntf-stage" :data-stage="st.key">
            <span
              v-if="st.no > 1"
              class="ntf-stage-arrow"
              aria-hidden="true"
              v-html="ICON.chevron"
            />
            <header class="ntf-stage-head">
              <span class="ntf-stage-no">{{ st.no }}</span>
              <span class="ntf-stage-title">{{ st.title }}</span>
              <span class="ntf-stage-value" :class="{ 'is-text': !/^\d/.test(st.value.n) }">
                <b>{{ st.value.n }}</b
                ><small v-if="st.value.u">{{ st.value.u }}</small>
              </span>
            </header>

            <div v-if="st.key === 'dedup'" class="ntf-stage-body">
              <FieldChoice
                id="notifier_episode_dedup_strategy"
                label="剧集识别方式"
                variant="chips"
                :options="DEDUP_STRATEGIES"
                fallback="series"
              />
              <FieldTune
                id="notifier_dedup_ttl"
                label="有效期"
                unit="秒"
                integer
                strict
                compact
                hint="0 关闭去重，负数永不过期。"
              />
              <FieldTune
                id="notifier_dedup_max_size"
                label="缓存上限"
                unit="条"
                integer
                strict
                compact
                hint="只在内存模式下生效；≤0 不限。"
              />
              <FieldSwitch
                id="notifier_dedup_persistent"
                plain
                label="持久化到 SQLite"
                desc="重启后不丢记录；入队层要等 worker 重启才切换。"
              />
            </div>

            <div v-else-if="st.key === 'queue'" class="ntf-stage-body">
              <FieldTune
                id="notifier_notifier_queue_size"
                label="队列容量"
                unit="条"
                :min="10"
                integer
                strict
                compact
                hint="最多积压这么多条，至少 10。"
              />
              <FieldTune
                id="notifier_notifier_concurrency"
                label="并发发送"
                :min="1"
                integer
                strict
                compact
                hint="Emby 等横图时也会占一个。"
              />
              <FieldTune
                id="notifier_notifier_enqueue_timeout"
                label="入队等待"
                unit="秒"
                :min="0"
                strict
                compact
                hint="队列满时最多等这么久，超时写入死信。"
              />
              <p class="ntf-warn">
                <span aria-hidden="true" v-html="ICON.alert" />
                <span>保存容量和并发会重启通知 worker：等待中的延迟重试会写入死信。</span>
              </p>
            </div>

            <div v-else-if="st.key === 'agg'" class="ntf-stage-body">
              <FieldTune
                id="notifier_notifier_agg_window"
                label="聚合窗口"
                unit="秒"
                integer
                compact
                hint="0 关闭；从第一集到达起算，不顺延。"
              />
              <FieldTune
                id="notifier_notifier_agg_max"
                label="单批上限"
                unit="集"
                :min="2"
                integer
                strict
                compact
                hint="攒满立刻发送，至少 2。"
              />
              <p class="ntf-note">只合并同一剧集的多集；电影和其他类型直接发送。</p>
            </div>

            <div v-else class="ntf-stage-body">
              <button
                v-for="c in CHANNELS"
                :key="c.value"
                type="button"
                role="switch"
                class="ntf-channel"
                :class="{ on: types.includes(c.value) }"
                :aria-checked="types.includes(c.value)"
                :aria-labelledby="`ntf-ch-${c.value}`"
                :aria-describedby="`ntf-ch-${c.value}-desc`"
                @click="toggleChannel(c.value)"
              >
                <BrandLogo v-if="c.value === 'telegram'" name="telegram" :size="32" />
                <span v-else class="ntf-channel-logo" aria-hidden="true">
                  <span class="ntf-channel-glyph" v-html="ICON.terminal" />
                </span>
                <span class="ntf-channel-text">
                  <span :id="`ntf-ch-${c.value}`" class="ntf-channel-name">{{ c.label }}</span>
                  <span :id="`ntf-ch-${c.value}-desc`" class="ntf-channel-desc">{{ c.desc }}</span>
                </span>
                <SwitchTrack :on="types.includes(c.value)" />
              </button>
              <p v-if="!types.length" class="ntf-note">一个都不选时默认发到 Telegram。</p>
              <CfgNote v-if="unknownTypes.length" tone="danger">
                这些渠道没有注册：保存时通知器重建失败，整次保存会回滚。
                <span class="ntf-unknown">
                  <span v-for="t in unknownTypes" :key="t" class="ntf-unknown-tag">
                    {{ t }}
                    <button
                      type="button"
                      :aria-label="`删除未注册渠道 ${t}`"
                      @click="removeType(t)"
                    >
                      ×
                    </button>
                  </span>
                </span>
              </CfgNote>
              <FieldSwitch
                id="notifier_notifier_dry_run"
                plain
                tone="warn"
                label="演练模式"
                desc="只拦截主通知，正文写进 detail 日志。"
              />
              <template v-if="multiChannel">
                <FieldSwitch
                  id="notifier_notifier_parallel"
                  plain
                  label="并行发送"
                  desc="关闭时按顺序逐个发。"
                />
                <FieldSwitch
                  id="notifier_notifier_require_all"
                  plain
                  label="要求全部成功"
                  desc="任一渠道失败整条重试，已成功的会再收一次。"
                />
                <FieldTune
                  id="notifier_notifier_timeout"
                  label="单渠道超时"
                  unit="秒"
                  :min="0"
                  :max="120"
                  strict
                  compact
                  hint="0 不限时，最多 120。"
                />
              </template>
            </div>
          </div>
        </div>

        <div class="cfg-card ntf-retry">
          <div class="ntf-retry-chart">
            <div class="ntf-retry-head">
              <h3>失败后怎么重试</h3>
              <span v-if="timeline.length">
                全部失败时最多等 <b>{{ formatSeconds(Math.round(worstWait)) }}</b> 后写入死信
              </span>
              <span v-else>失败即写入死信，不重试</span>
            </div>
            <ol class="ntf-bars" aria-label="每次重试前的等待">
              <li class="ntf-bar-end">
                <span class="ntf-bar-mark" />
                <span class="ntf-bar-cap">首发</span>
              </li>
              <li v-for="t in timeline" :key="t.k" class="ntf-bar">
                <span class="ntf-bar-area">
                  <span
                    class="ntf-bar-col"
                    :style="{ height: Math.max(6, (t.hi / tallest) * 100) + '%' }"
                  >
                    <span class="ntf-bar-val">{{ t.text }}</span>
                    <i :style="{ height: t.hi > 0 ? (t.lo / t.hi) * 100 + '%' : '100%' }" />
                  </span>
                </span>
                <span class="ntf-bar-k">第 {{ t.k }} 次</span>
              </li>
              <li class="ntf-bar-end dead">
                <span class="ntf-bar-mark" />
                <span class="ntf-bar-cap">死信</span>
              </li>
            </ol>
            <p class="ntf-note">
              柱子实色是最短等待，浅色到抖动上限。4xx 错误和缺少 Token、Chat ID
              这类配置错误不重试，直接写入死信；对方返回 Retry-After
              时，等待不少于它（同样受封顶限制）。
            </p>
          </div>
          <div class="ntf-retry-fields">
            <FieldTune
              id="notifier_notifier_max_retry"
              label="重试次数"
              unit="次"
              :min="0"
              integer
              strict
              compact
              hint="首次发送之外再试几次。"
            />
            <FieldTune
              id="notifier_notifier_backoff_base"
              label="退避基数"
              unit="秒"
              :min="0"
              :step="0.5"
              strict
              compact
              hint="第 k 次前等 基数×2^(k−1)。"
            />
            <FieldTune
              id="notifier_notifier_backoff_max"
              label="退避封顶"
              unit="秒"
              :min="0"
              :max="3600"
              strict
              compact
              hint="0 不封顶，最多 3600。"
            />
            <FieldTune
              id="notifier_notifier_jitter"
              label="抖动比例"
              :min="0"
              :max="0.5"
              :step="0.05"
              strict
              compact
              :hint="jitterHint"
            />
          </div>
        </div>

        <NativeNotifyCard v-if="native" />
        <DeadletterInbox />
      </section>
    </div>
  </article>
</template>

<style scoped>
.ntf-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 20px;
}

/* 流水线：四列，列与列之间一个箭头 */
.ntf-pipe {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
.ntf-stage {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  border-left: 1px solid var(--border);
}
.ntf-stage:first-child {
  border-left: 0;
}
/* 列与列之间压在分隔线上的小箭头；颜色跟随当前强调色 */
.ntf-stage-arrow {
  position: absolute;
  left: -10px;
  top: 29px;
  z-index: 1;
  display: inline-grid;
  place-items: center;
  width: 19px;
  height: 19px;
  border-radius: 50%;
  color: var(--accent-text);
  background: var(--surface-2);
  box-shadow: 0 0 0 1px var(--border-strong);
}
.ntf-stage-arrow :deep(svg) {
  width: 11px;
  height: 11px;
  stroke-width: 3;
}
.ntf-stage-head {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  grid-template-areas: 'no title' 'value value';
  align-items: center;
  column-gap: 10px;
  row-gap: 10px;
  padding: 18px 18px 16px;
  border-bottom: 1px solid var(--border);
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--accent) 6%, transparent),
    transparent
  );
}
.ntf-stage-no {
  grid-area: no;
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 7px;
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 15%, transparent);
}
.ntf-stage-title {
  grid-area: title;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
}
.ntf-stage-value {
  grid-area: value;
  display: flex;
  align-items: baseline;
  gap: 5px;
}
.ntf-stage-value b {
  font-size: 28px;
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.02em;
  color: var(--text-strong);
  font-variant-numeric: tabular-nums;
}
.ntf-stage-value small {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
/* 读数是文字（关闭、Telegram）时小一号，免得比数字还抢眼 */
.ntf-stage-value.is-text b {
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.01em;
}
.ntf-pipe.dry [data-stage='channel'] .ntf-stage-value b {
  color: var(--state-warning);
}
.ntf-stage-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 16px 18px 18px;
}
.ntf-stage-body :deep(.cfg-switch.plain .cfg-switch-label) {
  font-size: var(--fs-sm);
}
.ntf-stage-body :deep(.cfg-switch.plain .cfg-switch-desc) {
  font-size: var(--fs-xs);
}
.ntf-stage-body :deep(.cfg-choice.chips .cfg-choice-item) {
  min-height: 28px;
  padding: 0 11px;
}
.ntf-warn,
.ntf-note {
  font-size: var(--fs-xs);
  line-height: 1.6;
  color: var(--text-faint);
  text-wrap: pretty;
}
.ntf-warn {
  display: flex;
  gap: 8px;
  padding: 9px 11px;
  border-radius: 10px;
  color: color-mix(in srgb, var(--state-warning) 80%, var(--text));
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--state-warning) 22%, transparent);
}
.ntf-warn > span:first-child {
  flex: 0 0 auto;
  display: inline-flex;
  padding-top: 2px;
}
.ntf-warn :deep(svg) {
  width: 13px;
  height: 13px;
}

/* 渠道：窄行，品牌标识 + 名字 + 开关 */
.ntf-channel {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 10px 11px;
  text-align: left;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  cursor: pointer;
  transition: border-color var(--motion-fast) var(--easing);
}
.ntf-channel:hover {
  border-color: var(--border-strong);
}
.ntf-channel:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.ntf-channel-logo {
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  background: var(--surface-3);
  color: var(--muted);
}
.ntf-channel-glyph {
  display: inline-flex;
}
.ntf-channel-glyph :deep(svg) {
  width: 15px;
  height: 15px;
}
.ntf-channel-text {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.ntf-channel-name {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-strong);
}
.ntf-channel-desc {
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.ntf-unknown {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}
.ntf-unknown-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 4px 0 9px;
  border-radius: 7px;
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
  color: var(--state-error);
  border: 1px solid color-mix(in srgb, var(--state-error) 45%, transparent);
}
.ntf-unknown-tag button {
  width: 20px;
  height: 20px;
  border-radius: 5px;
  color: inherit;
  cursor: pointer;
}

/* 重试：左边柱状图，右边参数 */
.ntf-retry {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 280px;
}
.ntf-retry-chart {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
  padding: 20px 22px;
}
.ntf-retry-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px 16px;
}
.ntf-retry-head h3 {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.ntf-retry-head span {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.ntf-retry-head b {
  color: var(--accent-text);
  font-weight: 700;
}
.ntf-bars {
  position: relative;
  display: flex;
  align-items: stretch;
  gap: 12px;
  height: 170px;
  list-style: none;
}
/* 基线：柱子底部 */
.ntf-bars::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 24px;
  height: 1px;
  background: var(--border-strong);
}
.ntf-bar {
  flex: 1 1 0;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.ntf-bar-area {
  flex: 1 1 auto;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  padding-top: 22px;
}
.ntf-bar-col {
  position: relative;
  width: min(40px, 100%);
  min-height: 6px;
  border-radius: 7px 7px 2px 2px;
  background: color-mix(in srgb, var(--accent) 16%, transparent);
  box-shadow: inset 0 1px 0 color-mix(in srgb, var(--accent) 55%, transparent);
}
.ntf-bar-col i {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  border-radius: 4px 4px 2px 2px;
  background: linear-gradient(
    180deg,
    var(--accent-2),
    color-mix(in srgb, var(--accent) 85%, transparent)
  );
}
.ntf-bar-val {
  position: absolute;
  bottom: calc(100% + 5px);
  left: 50%;
  transform: translateX(-50%);
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--accent-text);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.ntf-bar-k {
  flex: 0 0 24px;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  font-size: var(--fs-xs);
  color: var(--text-faint);
  white-space: nowrap;
}
/* 两端：基线上一个点（首发）/ 方块（死信），文字和「第 k 次」在同一行 */
.ntf-bar-end {
  flex: 0 0 32px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
}
.ntf-bar-mark {
  width: 9px;
  height: 9px;
  margin-bottom: -4.5px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow:
    0 0 0 3px var(--surface-2),
    0 0 10px var(--accent-glow);
}
.ntf-bar-end.dead .ntf-bar-mark {
  border-radius: 2px;
  background: var(--state-error);
  box-shadow: 0 0 0 3px var(--surface-2);
}
.ntf-bar-cap {
  flex: 0 0 24px;
  display: flex;
  align-items: flex-end;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
}
.ntf-bar-end.dead .ntf-bar-cap {
  color: var(--state-error);
}
.ntf-retry-chart > .ntf-note {
  margin-top: 18px;
}
.ntf-retry-fields {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 20px;
  border-left: 1px solid var(--border);
  background: color-mix(in srgb, var(--text) 2.5%, transparent);
}

@media (max-width: 1180px) {
  .ntf-pipe {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .ntf-stage:nth-child(3) {
    border-left: 0;
  }
  .ntf-stage:nth-child(n + 3) {
    border-top: 1px solid var(--border);
  }
  .ntf-stage:nth-child(3) .ntf-stage-arrow {
    display: none;
  }
}
@media (max-width: 900px) {
  .ntf-retry {
    grid-template-columns: minmax(0, 1fr);
  }
  .ntf-retry-fields {
    border-left: 0;
    border-top: 1px solid var(--border);
  }
}
@media (max-width: 640px) {
  .ntf-pipe {
    grid-template-columns: minmax(0, 1fr);
  }
  .ntf-stage {
    border-left: 0;
  }
  .ntf-stage + .ntf-stage {
    border-top: 1px solid var(--border);
  }
  .ntf-stage-arrow {
    display: none;
  }
}
</style>
