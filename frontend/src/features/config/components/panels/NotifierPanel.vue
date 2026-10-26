<script setup lang="ts">
// features/config/components/panels/NotifierPanel.vue —— 通知器
// 一条通知依次经过：去重 → 队列 → 剧集聚合 → 渠道（notifier/notifier_factory.py、notifier/worker.py）。
// NOTIFIER_TYPES 后端是逗号分隔的 str：前端按列表编辑，提交时由 fieldRegistry 拼成字符串。
// 已注册的渠道只有 telegram 和 dummy；严格模式下含未注册渠道会让通知器重建失败，保存整体回滚。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import CfgGroup from '../CfgGroup.vue'
import CfgNote from '../CfgNote.vue'
import CfgRow from '../CfgRow.vue'
import CfgHero from '../CfgHero.vue'
import SwitchTrack from '../SwitchTrack.vue'
import { useConfigStore } from '../../store'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)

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

const chain = computed(() => [
  {
    key: 'dedup',
    title: '去重',
    value:
      ttl.value === 0
        ? '已关闭'
        : ttl.value < 0
          ? `${strategyLabel.value} · 永不过期`
          : `${strategyLabel.value} · ${ttl.value} 秒`,
  },
  { key: 'queue', title: '队列', value: `容量 ${queueSize.value} · ${concurrency.value} 个协程` },
  {
    key: 'agg',
    title: '剧集聚合',
    value: aggWindow.value > 0 ? `${aggWindow.value} 秒窗口` : '已关闭',
  },
  {
    key: 'channel',
    title: '渠道',
    value: dryRun.value
      ? '演练（不发送）'
      : types.value.length
        ? types.value.map((t) => CHANNELS.find((c) => c.value === t)?.label ?? t).join(' + ')
        : 'Telegram（默认）',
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
    >
      <template #facts>
        <ol
          class="ntf-chain"
          :class="{ dry: dryRun }"
          aria-label="一条通知经过的环节（按表单当前值）"
        >
          <li v-for="c in chain" :key="c.key" class="ntf-stage">
            <span class="ntf-stage-title">{{ c.title }}</span>
            <span class="ntf-stage-value">{{ c.value }}</span>
          </li>
        </ol>
      </template>
      <CfgNote v-if="dryRun" tone="warn">
        演练模式已开启：主通知不会真正发出，正文写进 detail 日志。
      </CfgNote>
    </CfgHero>
    <div class="svc-panel-body">
      <CfgGroup
        title="送达渠道"
        :footnote="
          multiChannel
            ? '多个渠道时，「要求全部成功」开启后任一渠道失败整条通知都会重试，已成功的渠道会再收一次。'
            : '只有一个渠道时，并行发送、要求全部成功、单个渠道超时不生效，所以没有显示。'
        "
      >
        <p class="cfg-group-desc">可多选；一个都不选时默认发到 Telegram。</p>
        <button
          v-for="c in CHANNELS"
          :key="c.value"
          type="button"
          role="switch"
          class="cfg-switch-row ntf-channel"
          :class="{ on: types.includes(c.value) }"
          :aria-checked="types.includes(c.value)"
          :aria-labelledby="`ntf-ch-${c.value}`"
          :aria-describedby="`ntf-ch-${c.value}-desc`"
          @click="toggleChannel(c.value)"
        >
          <span class="cfg-switch-text">
            <span :id="`ntf-ch-${c.value}`" class="cfg-switch-label">{{ c.label }}</span>
            <span :id="`ntf-ch-${c.value}-desc`" class="cfg-switch-desc">{{ c.desc }}</span>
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
          <FieldInput
            id="notifier_notifier_timeout"
            label="单个渠道超时"
            type="number"
            suffix="秒"
            :min="0"
            :max="120"
            strict
            hint="0 表示不限时。"
          />
        </template>
      </CfgGroup>

      <CfgGroup title="队列" :meta="`容量 ${queueSize} · ${concurrency} 个协程`" collapsible>
        <FieldInput
          id="notifier_notifier_queue_size"
          label="队列容量"
          type="number"
          suffix="条"
          :min="10"
          integer
          strict
        />
        <FieldInput
          id="notifier_notifier_concurrency"
          label="消费协程数"
          type="number"
          :min="1"
          integer
          strict
        />
        <CfgNote tone="warn">
          保存这两项会重启通知 worker：正在等待的延迟重试会被取消并写入死信。
        </CfgNote>
        <FieldInput
          id="notifier_notifier_enqueue_timeout"
          label="入队等待"
          type="number"
          suffix="秒"
          :min="0"
          strict
          hint="队列满时最多等这么久；超时或填 0 时直接写入死信，不会静默丢弃。"
        />
      </CfgGroup>

      <CfgGroup
        title="失败重试"
        :meta="retryMeta"
        collapsible
        footnote="4xx 错误和缺少 Token、Chat ID 这类配置错误不重试，直接写入死信。对方返回 Retry-After 时，等待不少于它（同样受封顶限制）。"
      >
        <FieldInput
          id="notifier_notifier_max_retry"
          label="重试次数"
          type="number"
          suffix="次"
          :min="0"
          integer
          strict
          hint="首次发送之外再试几次；0 表示失败即写入死信。"
        />
        <FieldInput
          id="notifier_notifier_backoff_base"
          label="退避基数"
          type="number"
          suffix="秒"
          :min="0"
          step="0.5"
          strict
          hint="第 k 次重试前等待 基数 × 2^(k−1)。"
        />
        <FieldInput
          id="notifier_notifier_backoff_max"
          label="退避封顶"
          type="number"
          suffix="秒"
          :min="0"
          :max="3600"
          strict
          hint="0 表示不封顶。"
        />
        <FieldInput
          id="notifier_notifier_jitter"
          label="抖动比例"
          type="number"
          :min="0"
          :max="0.5"
          step="0.05"
          strict
          hint="每次等待随机上下浮动这个比例，0–0.5。"
        />
        <CfgRow v-if="timeline.length" label="实际等待" size="auto">
          <ol class="ntf-timeline" aria-label="每次重试前的等待">
            <li v-for="t in timeline" :key="t.k" class="ntf-step">
              <span class="ntf-step-k">第 {{ t.k }} 次</span>
              <span class="ntf-step-v">{{ t.text }}</span>
            </li>
          </ol>
        </CfgRow>
      </CfgGroup>

      <CfgGroup
        title="剧集聚合"
        :meta="aggWindow > 0 ? `${aggWindow} 秒窗口 · 最多 ${aggMax} 集` : '已关闭'"
        collapsible
        footnote="只合并同一剧集的多集，电影和其他类型直接发送。"
      >
        <FieldInput
          id="notifier_notifier_agg_window"
          label="聚合窗口"
          type="number"
          suffix="秒"
          hint="0 表示关闭。从第一集到达开始计时，后续到达不顺延。"
        />
        <FieldInput
          id="notifier_notifier_agg_max"
          label="单批上限"
          type="number"
          suffix="集"
          :min="2"
          integer
          strict
          hint="攒满立刻发送。"
        />
      </CfgGroup>

      <CfgGroup title="去重" :meta="chain[0].value" collapsible>
        <FieldChoice
          id="notifier_episode_dedup_strategy"
          label="剧集识别方式"
          :options="DEDUP_STRATEGIES"
          fallback="series"
        />
        <FieldInput
          id="notifier_dedup_ttl"
          label="TTL"
          type="number"
          suffix="秒"
          integer
          strict
          hint="0 表示关闭去重，负数表示永不过期。"
        />
        <FieldInput
          id="notifier_dedup_max_size"
          label="缓存上限"
          type="number"
          suffix="条"
          integer
          strict
          hint="只在内存模式下生效；0 或负数表示不限。"
        />
        <FieldSwitch
          id="notifier_dedup_persistent"
          label="持久化到 SQLite"
          desc="重启后不丢去重记录。入口层保存后立即生效；入队层要等通知 worker 重启后才切换。"
        />
      </CfgGroup>
    </div>
  </article>
</template>

<style scoped>
/* 一条通知经过的环节：一行文字流，环节之间用 › 连接 */
.ntf-chain {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 0;
  list-style: none;
}
.ntf-stage {
  display: inline-flex;
  align-items: baseline;
  gap: 7px;
}
.ntf-stage + .ntf-stage::before {
  content: '›';
  margin: 0 12px;
  color: var(--faint);
  font-size: var(--fs-md);
}
.ntf-stage-title {
  font-size: var(--fs-sm);
  color: var(--faint);
}
.ntf-stage-value {
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--text);
}
.ntf-chain.dry .ntf-stage:last-child .ntf-stage-value {
  color: var(--state-warning);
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
.ntf-timeline {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
  list-style: none;
}
.ntf-step {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  height: 26px;
  padding: 0 10px;
  border-radius: 7px;
  background: var(--surface-2);
  line-height: 26px;
}
.ntf-step-k {
  font-size: var(--fs-xs);
  color: var(--faint);
}
.ntf-step-v {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-strong);
  font-variant-numeric: tabular-nums;
}
</style>
