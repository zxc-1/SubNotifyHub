<script setup lang="ts">
// features/config/components/panels/EmbyPanel.vue —— Emby Server
// 主体是一张「服务器控制台」：左边是这台 Emby 是谁、连没连上，右边填地址和 Key。
// 通知由 Emby 推送到 POST /emby/webhook 触发，不依赖这里的地址和 Key；地址和 Key 只用于本服务主动访问 Emby。
// 下面一张卡把「等横图」画成时间线：推送到达后每隔 N 秒问一次 Emby，找到背景图就停，超时改用海报
// （notifier/service/enrich_covers_probe_ops.py wait_for_emby_fanart；间隔 EMBY_WAIT_FOR_IMAGE_INTERVAL，默认 3 秒，后端按至少 1 秒取整）。
// 原生媒体后端可用时最下面多一张原生卡片（推送怎么处理、同步删除），各自保存，不进底部保存条。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldTune from '../FieldTune.vue'
import CfgHero from '../CfgHero.vue'
import NativeEmbyCard from '../native/NativeEmbyCard.vue'
import { useNativeGate } from '../native/useNativeGate'
import BrandLogo from '@/components/BrandLogo.vue'
import { useConfigStore } from '../../store'
import { useBackgroundCheck, useProbe } from '../../probe'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)
const probe = useProbe('emby')
const background = useBackgroundCheck('emby')
const native = useNativeGate()

const EMBY_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 10l4.553-2.276A1 1 0 0 1 21 8.618v6.764a1 1 0 0 1-1.447.894L15 14"/><rect x="3" y="6" width="12" height="12" rx="2"/></svg>`

const INTERVAL_PRESETS = [
  { value: 2, label: '2 秒' },
  { value: 3, label: '3 秒' },
  { value: 5, label: '5 秒' },
]
const WAIT_PRESETS = [
  { value: 0, label: '不等待' },
  { value: 15, label: '15 秒' },
  { value: 30, label: '30 秒' },
  { value: 60, label: '60 秒' },
]

// 地址和 Key 用在哪：都是本服务主动访问 Emby 的地方。
const USES = [
  { key: 'art', icon: ICON.image, title: '海报和背景图', desc: '通知和页面里的图片' },
  { key: 'wait', icon: ICON.clock, title: '缺横图时回查', desc: '就是下面的等横图' },
  { key: 'home', icon: ICON.film, title: '首页统计', desc: '媒体总数、最近入库' },
  { key: 'dedup', icon: ICON.layers, title: '媒体去重', desc: '扫描媒体库找重复' },
]

// 字段缺失时按后端默认值显示（EMBY_WAIT_FOR_IMAGE_ENABLED 默认 True）。
function truthy(v: unknown, fallback: boolean): boolean {
  if (v == null || v === '') return fallback
  return v === true || v === 'true' || v === 1 || v === '1'
}

const waitEnabled = computed(() => truthy(current.value.settings_emby_wait_image, true))
const waitSeconds = computed(() => {
  const n = Number(current.value.settings_emby_wait_image_max)
  return Number.isFinite(n) ? n : 15
})
const waiting = computed(() => waitEnabled.value && waitSeconds.value > 0)
// 和后端一致：int() 取整后至少 1 秒；没填时按默认 3 秒
const pollInterval = computed(() => {
  const raw = current.value.settings_emby_wait_image_interval
  const n = raw == null || raw === '' ? NaN : Math.trunc(Number(raw))
  return Number.isFinite(n) ? Math.max(1, n) : 3
})
const workerCount = computed(() => {
  const n = Number(current.value.notifier_notifier_concurrency)
  return Number.isFinite(n) && n > 0 ? n : 3
})

// 时间线上的刻度：每次询问 Emby 的时刻。点多时隔几个标一次秒数，最多标 6 个；太长时只画均匀的点。
const ticks = computed(() => {
  if (!waiting.value) return []
  const max = waitSeconds.value
  const step = pollInterval.value
  const exact = max / step <= 20
  const count = Math.min(Math.floor(max / step), 20)
  const every = count <= 8 ? 1 : Math.ceil(count / 6)
  const out: Array<{ at: number; label: string }> = []
  for (let k = 1; k <= count; k++) {
    const t = exact ? k * step : Math.round((k * max) / count)
    if (t >= max) break
    out.push({ at: (t / max) * 100, label: exact && k % every === 0 ? `${t}s` : '' })
  }
  return out
})

const host = computed(() => {
  const raw = String(current.value.settings_emby_base_url ?? '').trim()
  return raw.replace(/^[a-z]+:\/\//i, '').replace(/\/.*$/, '')
})

const identity = computed(() => {
  const p = probe.value
  const f = services.value.emby?.facts
  const name = String(f?.server_name ?? '')
  if (p.status === 'ok') return { title: name || '已连接', tone: 'ok' }
  if (p.status === 'err') return { title: '连接失败', tone: 'err' }
  if (p.status === 'loading') return { title: '检测中…', tone: 'loading' }
  return { title: host.value ? '未测试' : '还没连接 Emby', tone: 'idle' }
})

const facts = computed(() => {
  const p = probe.value
  const f = services.value.emby?.facts
  return [
    { k: '地址', v: host.value || '未填写', mono: !!host.value },
    { k: '版本', v: p.status === 'ok' && f?.version ? String(f.version) : '—', mono: true },
    { k: '延迟', v: p.latency != null ? `${p.latency} ms` : '—', mono: true },
  ]
})

async function onTest(): Promise<void> {
  const url = String(current.value.settings_emby_base_url ?? '')
    .trim()
    .replace(/\/$/, '')
  const key = String(current.value.settings_emby_api_key ?? '').trim()
  if (!url || !key) {
    toast.warn('请先填写 Emby 地址和 API Key')
    return
  }
  const before = { ...store.services.emby }
  store.setServiceState('emby', { status: 'loading' })
  const t0 = performance.now()
  try {
    const r = await store.api.tests.emby({ url, key: isPhantom(key) ? '' : key })
    const sn = r.server?.server_name ?? ''
    store.setServiceState('emby', {
      status: 'ok',
      latency_ms: performance.now() - t0,
      message: sn,
      facts: { server_name: sn, version: r.server?.version ?? '' },
    })
    toast.success(`Emby 连接成功${sn ? ' · ' + sn : ''}`)
  } catch (err) {
    if (store.restoreIfTestCancelled('emby', before, err)) return
    const msg = err instanceof Error ? err.message : '连接失败'
    store.setServiceState('emby', { status: 'err', message: msg })
    toast.error(`Emby 连接失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="emby">
    <CfgHero :icon="EMBY_ICON" title="Emby Server" subtitle="媒体库 · 封面 · 首页" service="emby" />
    <div class="svc-panel-body">
      <section class="svc-section emby-body">
        <div class="cfg-card emby-console">
          <div class="emby-id" :data-tone="identity.tone">
            <BrandLogo class="emby-app" name="emby" :size="52" :muted="!host" />
            <span class="cfg-eyebrow">EMBY 服务器</span>
            <strong class="emby-id-name">{{ identity.title }}</strong>
            <dl class="emby-facts">
              <div v-for="f in facts" :key="f.k">
                <dt>{{ f.k }}</dt>
                <dd :class="{ mono: f.mono }">{{ f.v }}</dd>
              </div>
            </dl>
            <p v-if="probe.message" class="emby-id-msg">{{ probe.message }}</p>
            <p class="emby-id-bg" :data-tone="background.tone">
              <span class="emby-dot" />{{ background.text }}
            </p>
            <button
              type="button"
              class="cfg-hero-btn emby-test"
              title="用表单里的地址和 Key 请求 /Users 和 /System/Info/Public：证明本服务连得上 Emby、Key 有效，不证明你的浏览器能打开这个地址"
              :disabled="services.emby?.status === 'loading'"
              @click="onTest"
            >
              {{ services.emby?.status === 'loading' ? '检测中…' : '测试连接' }}
            </button>
          </div>
          <div class="emby-connect">
            <FieldInput
              id="settings_emby_base_url"
              label="Emby 地址"
              type="url"
              placeholder="http://192.168.1.100:8096"
              hint="首页「最近入库」的跳转链接也用它拼成，所以你的浏览器也要能打开。"
            />
            <FieldSecret
              id="settings_emby_api_key"
              label="API Key"
              placeholder="在 Emby 管理后台生成"
            />
            <div class="emby-uses-head">
              <b>地址和 Key 只用于本服务主动访问 Emby</b>
              <small>通知由 Emby 推送触发，不填也能收到</small>
            </div>
            <ul class="emby-uses">
              <li v-for="u in USES" :key="u.key">
                <span class="emby-use-icon" aria-hidden="true" v-html="u.icon" />
                <span class="emby-use-text">
                  <b>{{ u.title }}</b>
                  <small>{{ u.desc }}</small>
                </span>
              </li>
            </ul>
          </div>
        </div>

        <div class="cfg-card emby-wait">
          <div class="emby-wait-head">
            <div>
              <h3>横图等待</h3>
              <p>
                入库时本地 fanart、Emby 和 TMDB 背景图都没有，就先等 Emby
                生成横图再发通知。只等横图，不会让 Emby 去抓取；保存后立即生效。
              </p>
            </div>
            <FieldSwitch
              id="settings_emby_wait_image"
              :fallback="true"
              plain
              :label="waitEnabled ? '等待' : '不等待'"
            />
          </div>

          <div class="emby-timeline" :class="{ off: !waiting }" aria-hidden="true">
            <div class="emby-tl-end start">
              <span class="emby-tl-node" v-html="ICON.inbox" />
              <b>推送到达</b>
              <small>0 秒</small>
            </div>
            <div class="emby-tl-track">
              <span class="emby-tl-caption">{{
                waiting
                  ? `每 ${pollInterval} 秒问一次 Emby，有横图就立刻发`
                  : '不等待：直接用海报发出'
              }}</span>
              <span class="emby-tl-line" />
              <span
                v-for="t in ticks"
                :key="t.at"
                class="emby-tl-tick"
                :style="{ left: `${t.at}%` }"
              >
                <i />
                <small v-if="t.label">{{ t.label }}</small>
              </span>
            </div>
            <div class="emby-tl-end stop">
              <span class="emby-tl-node" v-html="ICON.image" />
              <b>改用海报</b>
              <small>{{ waiting ? `${waitSeconds} 秒后` : '立即' }}</small>
            </div>
          </div>

          <div class="emby-wait-tunes">
            <FieldTune
              id="settings_emby_wait_image_max"
              label="最长等待"
              unit="秒"
              integer
              :presets="WAIT_PRESETS"
              :format="(n) => (n <= 0 ? '不等待' : `${n} 秒`)"
              :disabled="!waitEnabled"
              disabled-text="已关闭"
              :hint="`等待期间占用一个通知协程（共 ${workerCount} 个），设得太长会拖慢其他通知；需要上面的地址和 Key，否则直接用海报。`"
            />
            <FieldTune
              id="settings_emby_wait_image_interval"
              label="回查间隔"
              unit="秒"
              integer
              :presets="INTERVAL_PRESETS"
              :format="(n) => `${Math.max(1, Math.trunc(n))} 秒`"
              :disabled="!waiting"
              disabled-text="不等待时不用"
              hint="每隔多久问一次 Emby；越短越早发出，但请求越多。小于 1 秒按 1 秒算。"
            />
          </div>
        </div>

        <NativeEmbyCard v-if="native" />
      </section>
    </div>
  </article>
</template>

<style scoped>
.emby-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 20px;
}

/* 服务器控制台：左边身份，右边连接表单 */
.emby-console {
  --brand: #52b54b;
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  overflow: hidden;
}
.emby-id {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 22px;
  border-right: 1px solid var(--border);
  background: linear-gradient(
    160deg,
    color-mix(in srgb, var(--brand) 13%, transparent),
    transparent 62%
  );
}
/* Emby 官方应用图标；还没填地址时 BrandLogo 自己退成灰色 */
.emby-app {
  margin-bottom: 10px;
}
.emby-id-name {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.2;
  color: var(--text-strong);
  overflow-wrap: anywhere;
}
.emby-id[data-tone='err'] .emby-id-name {
  color: var(--state-error);
}
.emby-id[data-tone='idle'] .emby-id-name {
  color: var(--muted);
}
/* 规格表：一行一项，标签靠左、取值靠右，行间细线 */
.emby-facts {
  width: 100%;
  margin-top: 12px;
  font-size: var(--fs-sm);
  border-top: 1px solid var(--border);
}
.emby-facts div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 14px;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
}
.emby-facts dt {
  flex: 0 0 auto;
  color: var(--text-faint);
}
.emby-facts dd {
  min-width: 0;
  color: var(--text);
  text-align: right;
  overflow-wrap: anywhere;
}
.emby-facts dd.mono {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.95em;
}
.emby-id-msg {
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--state-error);
  overflow-wrap: anywhere;
}
.emby-id-bg {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 6px 0 16px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.emby-dot {
  flex: 0 0 auto;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle);
}
.emby-id-bg[data-tone='ok'] .emby-dot {
  background: var(--state-success);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-success) 70%, transparent);
}
.emby-id-bg[data-tone='warn'] .emby-dot {
  background: var(--state-warning);
}
.emby-id-bg[data-tone='err'] .emby-dot {
  background: var(--state-error);
}
/* 按钮压到底边；上面那行留出至少 16px */
.emby-test {
  width: 100%;
  margin-top: auto;
}

.emby-connect {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
  padding: 22px 24px;
}
.emby-uses-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-top: 4px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}
.emby-uses-head b {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
}
.emby-uses-head small {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.emby-uses {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-top: -6px;
  list-style: none;
}
.emby-uses li {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 12px;
  border-radius: 12px;
  background: color-mix(in srgb, var(--text) 3.5%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 5%, transparent);
}
.emby-use-icon {
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  color: var(--brand);
  background: color-mix(in srgb, var(--brand) 14%, transparent);
}
.emby-use-icon :deep(svg) {
  width: 14px;
  height: 14px;
}
.emby-use-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.emby-use-text b {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
}
.emby-use-text small {
  font-size: var(--fs-xs);
  line-height: 1.5;
  color: var(--text-faint);
}

/* 横图等待：时间线 */
.emby-wait {
  --brand: #52b54b;
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 20px 22px 22px;
}
.emby-wait-tunes {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 16px 24px;
  align-items: start;
}
.emby-wait-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
}
.emby-wait-head h3 {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.emby-wait-head p {
  max-width: 760px;
  margin-top: 4px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
  text-wrap: pretty;
}
.emby-wait-head :deep(.cfg-switch) {
  flex: 0 0 auto;
  width: auto;
  gap: 10px;
}
.emby-timeline {
  display: grid;
  grid-template-columns: 96px minmax(0, 1fr) 96px;
  align-items: center;
  gap: 10px;
  padding: 18px 16px 14px;
  border-radius: 13px;
  background: var(--surface-1);
  border: 1px solid var(--border);
}
.emby-tl-end {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  text-align: center;
}
.emby-tl-end b {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
}
.emby-tl-end small {
  font-size: var(--fs-xs);
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.emby-tl-node {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  color: var(--brand);
  background: color-mix(in srgb, var(--brand) 14%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--brand) 35%, transparent);
}
.emby-tl-end.stop .emby-tl-node {
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 35%, transparent);
}
.emby-tl-node :deep(svg) {
  width: 15px;
  height: 15px;
}
.emby-tl-track {
  position: relative;
  height: 54px;
}
.emby-tl-caption {
  position: absolute;
  top: 0;
  left: 50%;
  transform: translateX(-50%);
  font-size: var(--fs-xs);
  color: var(--text-faint);
  white-space: nowrap;
}
.emby-tl-line {
  position: absolute;
  top: 26px;
  left: 0;
  right: 0;
  height: 2px;
  border-radius: 1px;
  background: linear-gradient(90deg, var(--brand), var(--accent));
  opacity: 0.7;
}
/* 刻度：实心小点 + 一圈底色描边，压在线上像打了孔 */
.emby-tl-tick {
  position: absolute;
  top: 27px;
  display: flex;
  flex-direction: column;
  align-items: center;
  transform: translate(-50%, -4px);
}
.emby-tl-tick i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: color-mix(in srgb, var(--brand) 75%, var(--accent));
  box-shadow: 0 0 0 3px var(--surface-1);
}
.emby-tl-tick small {
  margin-top: 7px;
  font-size: 10.5px;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.emby-timeline.off .emby-tl-line {
  background: color-mix(in srgb, var(--text) 14%, transparent);
}
.emby-timeline.off .emby-tl-end.start .emby-tl-node {
  color: var(--text-faint);
  background: color-mix(in srgb, var(--text) 8%, transparent);
  box-shadow: none;
}

@media (max-width: 1100px) {
  .emby-uses {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 860px) {
  .emby-console {
    grid-template-columns: minmax(0, 1fr);
  }
  .emby-id {
    border-right: 0;
    border-bottom: 1px solid var(--border);
  }
}
@media (max-width: 860px) {
  .emby-wait-tunes {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 560px) {
  .emby-timeline {
    grid-template-columns: 64px minmax(0, 1fr) 64px;
    padding: 14px 10px 10px;
  }
  /* 说明会折成两行：线和刻度往下挪，刻度不再标秒数 */
  .emby-tl-track {
    height: 64px;
  }
  .emby-tl-caption {
    white-space: normal;
    width: 100%;
    line-height: 1.35;
    text-align: center;
  }
  .emby-tl-line {
    top: 42px;
  }
  .emby-tl-tick {
    top: 43px;
  }
  .emby-tl-tick small {
    display: none;
  }
  .emby-wait-head {
    flex-direction: column;
    gap: 12px;
  }
}
</style>
