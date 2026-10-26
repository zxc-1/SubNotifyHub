<script setup lang="ts">
// features/config/components/panels/NotifierPanel.vue —— 通知器
// 一条通知依次经过：去重 → 队列 → 剧集聚合 → 渠道（notifier/notifier_factory.py、notifier/worker.py）。
// NOTIFIER_TYPES 后端是逗号分隔的 str：前端按列表编辑，提交时由 fieldRegistry 拼成字符串。
// 已注册的渠道只有 telegram 和 dummy；严格模式下含未注册渠道会让通知器重建失败，保存整体回滚。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTune from '../FieldTune.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgTile from '../CfgTile.vue'
import CfgHero from '../CfgHero.vue'
import CfgFlow, { type FlowNode } from '../CfgFlow.vue'
import BrandMark from '../BrandMark.vue'
import SwitchTrack from '../SwitchTrack.vue'
import { useConfigStore } from '../../store'
import { formatSeconds } from '../../probe'
import { ICON } from '../../icons'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)

const BELL_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>`

const CHANNELS = [
  { value: 'telegram', label: 'Telegram', desc: '发到 Telegram Bot 面板里配置的 Chat ID。' },
  { value: 'dummy', label: '演练渠道 dummy', desc: '不发送，只把正文写进 detail 日志。' },
]
const KNOWN = new Set(CHANNELS.map((c) => c.value))

const QUEUE_PRESETS = [
  { value: 200, label: '200' },
  { value: 800, label: '800' },
  { value: 2000, label: '2000' },
]
const WORKER_PRESETS = [
  { value: 1, label: '1' },
  { value: 3, label: '3' },
  { value: 5, label: '5' },
  { value: 8, label: '8' },
]
const ENQUEUE_PRESETS = [
  { value: 0, label: '不等' },
  { value: 2, label: '2 秒' },
  { value: 5, label: '5 秒' },
]
const RETRY_PRESETS = [
  { value: 0, label: '不重试' },
  { value: 3, label: '3 次' },
  { value: 5, label: '5 次' },
]
const BASE_PRESETS = [
  { value: 1, label: '1 秒' },
  { value: 2, label: '2 秒' },
  { value: 5, label: '5 秒' },
]
const CAP_PRESETS = [
  { value: 0, label: '不封顶' },
  { value: 60, label: '1 分钟' },
  { value: 300, label: '5 分钟' },
]
const JITTER_SCALE = [
  { value: 0, label: '0%' },
  { value: 0.1, label: '10%' },
  { value: 0.2, label: '20%' },
  { value: 0.3, label: '30%' },
  { value: 0.4, label: '40%' },
  { value: 0.5, label: '50%' },
]
const AGG_PRESETS = [
  { value: 0, label: '关闭' },
  { value: 30, label: '30 秒' },
  { value: 60, label: '1 分钟' },
  { value: 300, label: '5 分钟' },
]
const AGG_MAX_PRESETS = [
  { value: 10, label: '10 集' },
  { value: 20, label: '20 集' },
  { value: 50, label: '50 集' },
]
const TTL_PRESETS = [
  { value: 0, label: '关闭' },
  { value: 600, label: '10 分钟' },
  { value: 3600, label: '1 小时' },
  { value: -1, label: '永不过期' },
]
const SIZE_PRESETS = [
  { value: 5000, label: '5000' },
  { value: 20000, label: '2 万' },
  { value: 0, label: '不限' },
]
const TIMEOUT_PRESETS = [
  { value: 0, label: '不限时' },
  { value: 15, label: '15 秒' },
  { value: 30, label: '30 秒' },
]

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
const strategyLabel = computed(() =>
  String(current.value.notifier_episode_dedup_strategy ?? 'series') === 'path'
    ? '按路径'
    : '按剧集',
)
const aggWindow = computed(() => num('notifier_notifier_agg_window', 30))
const aggMax = computed(() => num('notifier_notifier_agg_max', 20))
const queueSize = computed(() => num('notifier_notifier_queue_size', 800))
const concurrency = computed(() => num('notifier_notifier_concurrency', 3))
const maxRetry = computed(() => num('notifier_notifier_max_retry', 3))
const backoffBase = computed(() => num('notifier_notifier_backoff_base', 2))
const backoffMax = computed(() => num('notifier_notifier_backoff_max', 60))
const jitter = computed(() => num('notifier_notifier_jitter', 0.1))

const channelText = computed(() =>
  types.value.length
    ? types.value.map((t) => CHANNELS.find((c) => c.value === t)?.label ?? t).join(' + ')
    : 'Telegram',
)

const nodes = computed<FlowNode[]>(() => [
  {
    key: 'dedup',
    label: '去重',
    icon: ICON.filter,
    text: ttl.value === 0 || ttl.value < 0,
    value: ttl.value === 0 ? '已关闭' : ttl.value < 0 ? '永不过期' : formatSeconds(ttl.value),
    lines: [
      { text: `${strategyLabel.value}判断重复`, tone: ttl.value === 0 ? undefined : 'accent' },
      { text: '同一条在有效期内只发一次' },
    ],
  },
  {
    key: 'queue',
    label: '队列',
    icon: ICON.inbox,
    value: String(queueSize.value),
    unit: '条',
    lines: [
      { text: `${concurrency.value} 个协程并发发送`, tone: 'accent' },
      { text: retryMeta.value },
    ],
  },
  {
    key: 'agg',
    label: '剧集聚合',
    icon: ICON.layers,
    text: aggWindow.value <= 0,
    value: aggWindow.value > 0 ? formatSeconds(aggWindow.value) : '已关闭',
    lines:
      aggWindow.value > 0
        ? [
            { text: `同一剧集攒一批，最多 ${aggMax.value} 集`, tone: 'accent' },
            { text: '电影直接发送' },
          ]
        : [{ text: '每集单独发送' }],
  },
  {
    key: 'channel',
    label: '渠道',
    icon: ICON.send,
    focus: !dryRun.value,
    text: true,
    value: dryRun.value ? '演练（不发送）' : channelText.value,
    tone: dryRun.value ? 'warn' : undefined,
    lines: dryRun.value
      ? [{ text: '正文写进 detail 日志', tone: 'warn' }]
      : [
          {
            text: types.value.length ? '按选择的渠道发送' : '没选渠道时默认 Telegram',
            tone: 'accent',
          },
        ],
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
  const out: Array<{ k: number; text: string }> = []
  for (let k = 1; k <= n; k++) {
    let b = backoffBase.value * 2 ** (k - 1)
    if (cap != null) b = Math.min(b, cap)
    const lo = Math.max(0, b * (1 - jr))
    let hi = b * (1 + jr)
    if (cap != null) hi = Math.min(hi, cap)
    out.push({ k, text: jr > 0 ? fmtRange(lo, hi) : fmtRange(b, b) })
  }
  return out
})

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

const retryMeta = computed(() => {
  if (maxRetry.value <= 0) return '不重试'
  const cap = backoffMax.value > 0 ? ` · ${backoffMax.value} 秒封顶` : ' · 不封顶'
  return `最多重试 ${maxRetry.value} 次 · ${backoffBase.value} 秒起${cap}`
})

// 自检结果只用状态胶囊表达：链路已经按表单值列出渠道和队列，再列一遍「保存时」的值是重复信息；
// 表单改过之后胶囊会变成「配置已修改，需重新测试」。
async function onTest(): Promise<void> {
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
      <section class="svc-section cfg-overview">
        <CfgFlow :nodes="nodes" label="一条通知经过的环节（按表单当前值）" />
        <CfgNote v-if="dryRun" tone="warn">
          演练模式已开启：主通知不会真正发出，正文写进 detail 日志。
        </CfgNote>
      </section>

      <CfgSection
        title="送达渠道"
        meta="可多选 · 不选时默认 Telegram"
        :footnote="
          multiChannel
            ? '多个渠道时，「要求全部成功」开启后任一渠道失败整条通知都会重试，已成功的渠道会再收一次。'
            : '只有一个渠道时，并行发送、要求全部成功、单个渠道超时不生效，所以没有显示。'
        "
      >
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
          <span class="ntf-channel-logo" aria-hidden="true">
            <BrandMark v-if="c.value === 'telegram'" name="telegram" />
            <span v-else class="ntf-channel-glyph" v-html="ICON.terminal" />
          </span>
          <span class="ntf-channel-text">
            <span :id="`ntf-ch-${c.value}`" class="ntf-channel-name">{{ c.label }}</span>
            <span :id="`ntf-ch-${c.value}-desc`" class="ntf-channel-desc">{{ c.desc }}</span>
          </span>
          <SwitchTrack :on="types.includes(c.value)" />
        </button>
        <CfgNote v-if="unknownTypes.length" tone="danger">
          这些渠道没有注册：保存时通知器重建失败，整次保存会回滚。请删除后再保存。
          <span class="ntf-unknown">
            <span v-for="t in unknownTypes" :key="t" class="ntf-unknown-tag">
              {{ t }}
              <button type="button" :aria-label="`删除未注册渠道 ${t}`" @click="removeType(t)">
                ×
              </button>
            </span>
          </span>
        </CfgNote>
        <FieldSwitch
          id="notifier_notifier_dry_run"
          label="演练模式"
          tone="warn"
          wide
          desc="只拦截主通知，正文写进 detail 日志；去重、聚合、写入最近入库照常执行。去重报告、HDHive 签到、Bot 回复不受影响。"
        />
        <template v-if="multiChannel">
          <FieldSwitch
            id="notifier_notifier_parallel"
            label="并行发送"
            desc="同时发往所有渠道；关闭时按顺序逐个发送。"
          />
          <FieldSwitch
            id="notifier_notifier_require_all"
            label="要求全部成功"
            desc="关闭后至少一个渠道成功即可。"
          />
          <FieldTune
            id="notifier_notifier_timeout"
            label="单个渠道超时"
            unit="秒"
            :min="0"
            :max="120"
            strict
            wide
            :presets="TIMEOUT_PRESETS"
            :format="(n) => (n === 0 ? '不限时' : `${n} 秒`)"
            hint="0 表示不限时，最多 120 秒。"
          />
        </template>
      </CfgSection>

      <CfgSection title="队列" :meta="`容量 ${queueSize} · ${concurrency} 个协程`" collapsible>
        <FieldTune
          id="notifier_notifier_queue_size"
          label="队列容量"
          unit="条"
          :min="10"
          integer
          strict
          :presets="QUEUE_PRESETS"
          hint="最多积压这么多条待发通知，至少 10。"
        />
        <FieldTune
          id="notifier_notifier_concurrency"
          label="消费协程数"
          unit="个协程"
          :min="1"
          integer
          strict
          :presets="WORKER_PRESETS"
          hint="同时发送的通知数；Emby 等横图时也会占一个。"
        />
        <CfgNote tone="warn">
          保存这两项会重启通知 worker：正在等待的延迟重试会被取消并写入死信。
        </CfgNote>
        <FieldTune
          id="notifier_notifier_enqueue_timeout"
          label="入队等待"
          unit="秒"
          :min="0"
          strict
          wide
          :presets="ENQUEUE_PRESETS"
          :format="(n) => (n === 0 ? '不等' : `${n} 秒`)"
          hint="队列满时最多等这么久；超时或填 0 时直接写入死信，不会静默丢弃。"
        />
      </CfgSection>

      <CfgSection
        title="失败重试"
        :meta="retryMeta"
        collapsible
        footnote="4xx 错误和缺少 Token、Chat ID 这类配置错误不重试，直接写入死信。对方返回 Retry-After 时，等待不少于它（同样受封顶限制）。"
      >
        <FieldTune
          id="notifier_notifier_max_retry"
          label="重试次数"
          unit="次"
          :min="0"
          integer
          strict
          :presets="RETRY_PRESETS"
          :format="(n) => (n === 0 ? '不重试' : `${n} 次`)"
          hint="首次发送之外再试几次；0 表示失败即写入死信。"
        />
        <FieldTune
          id="notifier_notifier_backoff_base"
          label="退避基数"
          unit="秒"
          :min="0"
          :step="0.5"
          strict
          :presets="BASE_PRESETS"
          hint="第 k 次重试前等待 基数 × 2^(k−1)。"
        />
        <FieldTune
          id="notifier_notifier_backoff_max"
          label="退避封顶"
          unit="秒"
          :min="0"
          :max="3600"
          strict
          :presets="CAP_PRESETS"
          :format="(n) => (n === 0 ? '不封顶' : formatSeconds(n))"
          hint="单次等待最长这么久；0 表示不封顶，最多 3600 秒。"
        />
        <FieldTune
          id="notifier_notifier_jitter"
          label="抖动比例"
          :min="0"
          :max="0.5"
          :step="0.05"
          strict
          range
          :scale="JITTER_SCALE"
          :format="(n) => `±${Math.round(n * 100)}%`"
          hint="每次等待随机上下浮动这个比例，避免多条通知同时重试。"
        />
        <CfgTile
          v-if="timeline.length"
          label="实际等待"
          :readout="`最多 ${formatSeconds(Math.round(worstWait))}`"
          wide
          hint="按上面的参数算出的每次重试前的等待（含抖动范围）；全部失败后写入死信。"
        >
          <ol class="ntf-timeline" aria-label="每次重试前的等待">
            <li class="ntf-step is-first">首次发送</li>
            <li v-for="t in timeline" :key="t.k" class="ntf-step">
              <span class="ntf-step-k">第 {{ t.k }} 次</span>
              <span class="ntf-step-v">{{ t.text }}</span>
            </li>
            <li class="ntf-step is-last">死信</li>
          </ol>
        </CfgTile>
      </CfgSection>

      <CfgSection
        title="剧集聚合"
        :meta="aggWindow > 0 ? `${aggWindow} 秒窗口 · 最多 ${aggMax} 集` : '已关闭'"
        collapsible
        footnote="只合并同一剧集的多集，电影和其他类型直接发送。"
      >
        <FieldTune
          id="notifier_notifier_agg_window"
          label="聚合窗口"
          unit="秒"
          integer
          :presets="AGG_PRESETS"
          :format="(n) => (n <= 0 ? '关闭' : formatSeconds(n))"
          hint="从第一集到达开始计时，后续到达不顺延；0 表示关闭。"
        />
        <FieldTune
          id="notifier_notifier_agg_max"
          label="单批上限"
          unit="集"
          :min="2"
          integer
          strict
          :presets="AGG_MAX_PRESETS"
          hint="攒满立刻发送，至少 2。"
        />
      </CfgSection>

      <CfgSection title="去重" :meta="nodes[0].value" collapsible>
        <FieldChoice
          id="notifier_episode_dedup_strategy"
          label="剧集识别方式"
          :options="DEDUP_STRATEGIES"
          fallback="series"
        />
        <FieldSwitch
          id="notifier_dedup_persistent"
          label="持久化到 SQLite"
          desc="重启后不丢去重记录。入口层保存后立即生效；入队层要等通知 worker 重启后才切换。"
        />
        <FieldTune
          id="notifier_dedup_ttl"
          label="有效期"
          unit="秒"
          integer
          strict
          :presets="TTL_PRESETS"
          :format="(n) => (n === 0 ? '关闭去重' : n < 0 ? '永不过期' : formatSeconds(n))"
          hint="同一条在有效期内只发一次；0 关闭去重，负数永不过期。"
        />
        <FieldTune
          id="notifier_dedup_max_size"
          label="缓存上限"
          unit="条"
          integer
          strict
          :presets="SIZE_PRESETS"
          :format="(n) => (n <= 0 ? '不限' : `${n} 条`)"
          hint="只在内存模式下生效；0 或负数表示不限。"
        />
      </CfgSection>
    </div>
  </article>
</template>

<style scoped>
/* 渠道卡片：品牌标识 + 名称 + 说明，整张卡片是一个开关；选中时强调色描边 */
.ntf-channel {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  padding: 14px 16px;
  text-align: left;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  cursor: pointer;
  transition:
    border-color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.ntf-channel:hover {
  border-color: var(--border-strong);
}
.ntf-channel.on {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
  background:
    radial-gradient(
      280px 110px at 0% 0%,
      color-mix(in srgb, var(--accent) 11%, transparent),
      transparent 75%
    ),
    var(--surface-2);
}
.ntf-channel:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.ntf-channel-logo {
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 11px;
  background: var(--surface-3);
  box-shadow: inset 0 0 0 1px var(--border);
  color: var(--muted);
}
.ntf-channel-glyph {
  display: inline-flex;
}
.ntf-channel-glyph :deep(svg) {
  width: 18px;
  height: 18px;
}
.ntf-channel-text {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.ntf-channel-name {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-strong);
}
.ntf-channel-desc {
  font-size: var(--fs-sm);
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
/* 重试时间线：首次发送 → 每次重试前的等待 → 死信，用箭头串起来 */
.ntf-timeline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 0;
  list-style: none;
}
.ntf-step {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  height: 30px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background: var(--surface-1);
  line-height: 28px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.ntf-step + .ntf-step {
  margin-left: 26px;
  position: relative;
}
.ntf-step + .ntf-step::before {
  content: '';
  position: absolute;
  left: -21px;
  top: 50%;
  width: 16px;
  height: 2px;
  margin-top: -1px;
  border-radius: 1px;
  background: color-mix(in srgb, var(--accent) 55%, transparent);
}
.ntf-step.is-first {
  color: var(--text);
}
.ntf-step.is-last {
  color: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 35%, transparent);
}
.ntf-step-k {
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.ntf-step-v {
  font-weight: 700;
  color: var(--accent-text);
  font-variant-numeric: tabular-nums;
}
</style>
