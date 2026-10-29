<script setup lang="ts">
// features/config/components/RapidRuntimeTuning.vue —— Rapid 运行参数
// 并发 / 临时资源保留 / 后台清理（间隔 + 批大小）/ 本地缓存（上限 + 磁盘预留）。
// 仍绑定 config store 的 cloud115.rapid_* 字段，经 DirtyDock「应用变更」统一保存；
// 字段缺失时只展示后端默认值，不写回 store，避免凭空制造未保存改动。

import { computed } from 'vue'
import { useConfigStore } from '../store'
import { formatDuration } from '../rapidSourceMeta'

const CONCURRENCY = 'cloud115_rapid_batch_max_concurrency'
const TTL = 'cloud115_rapid_temp_resource_ttl_seconds'
const CLEANUP = 'cloud115_rapid_cleanup_batch_size'
const INTERVAL = 'cloud115_rapid_cleanup_interval_seconds'
const SPOOL_MAX = 'cloud115_rapid_spool_max_bytes'
const SPOOL_FREE = 'cloud115_rapid_spool_min_free_bytes'
const GIB = 1024 ** 3

// 与 settings/cloud115.py 的默认值与上下限一致；缓存以 GB 输入：上限至少 1 GB（再小放不下一个视频），
// 预留可为 0，GB 上界只防手误。
const LIMITS = {
  concurrency: { min: 1, max: 8, fallback: 2 },
  ttl: { min: 60, fallback: 3600 },
  cleanup: { min: 1, max: 500, fallback: 20 },
  interval: { min: 1, max: 86400, fallback: 300 },
  spoolMaxGb: { min: 1, max: 1024 * 1024, fallback: 100 * GIB },
  spoolFreeGb: { min: 0, max: 1024 * 1024, fallback: GIB },
}
const TTL_PRESETS = [
  { seconds: 1800, label: '30 分钟' },
  { seconds: 3600, label: '1 小时' },
  { seconds: 21600, label: '6 小时' },
  { seconds: 86400, label: '1 天' },
]
const INTERVAL_PRESETS = [
  { seconds: 60, label: '1 分钟' },
  { seconds: 300, label: '5 分钟' },
  { seconds: 900, label: '15 分钟' },
  { seconds: 3600, label: '1 小时' },
]
const SPOOL_PRESETS_GB = [20, 50, 100, 200]
const SCALE = Array.from({ length: LIMITS.concurrency.max }, (_, i) => i + 1)

const store = useConfigStore()

function readInt(id: string, fallback: number): number {
  const raw = store.current[id]
  const n = Number(raw)
  return raw == null || raw === '' || !Number.isFinite(n) ? fallback : Math.round(n)
}
function clamp(n: number, min: number, max = Number.POSITIVE_INFINITY): number {
  return Math.min(max, Math.max(min, Math.round(n)))
}

function gbText(bytes: number): string {
  return String(Math.round((bytes / GIB) * 10) / 10)
}

const concurrency = computed(() => readInt(CONCURRENCY, LIMITS.concurrency.fallback))
const ttl = computed(() => readInt(TTL, LIMITS.ttl.fallback))
const cleanup = computed(() => readInt(CLEANUP, LIMITS.cleanup.fallback))
const interval = computed(() => readInt(INTERVAL, LIMITS.interval.fallback))
const spoolMax = computed(() => readInt(SPOOL_MAX, LIMITS.spoolMaxGb.fallback))
const spoolFree = computed(() => readInt(SPOOL_FREE, LIMITS.spoolFreeGb.fallback))
const cleanupLabel = computed(() => `每 ${formatDuration(interval.value)} · ${cleanup.value} 项`)
const spoolLabel = computed(
  () => `上限 ${gbText(spoolMax.value)} GB · 预留 ${gbText(spoolFree.value)} GB`,
)
// 0–1 的无单位比例：CSS 里与 thumb 宽度做 calc，让填充终点正好落在 thumb 中心。
const fillRatio = computed(
  () =>
    (concurrency.value - LIMITS.concurrency.min) /
    (LIMITS.concurrency.max - LIMITS.concurrency.min),
)

function onConcurrency(event: Event): void {
  const n = Number((event.target as HTMLInputElement).value)
  store.setField(CONCURRENCY, clamp(n, LIMITS.concurrency.min, LIMITS.concurrency.max))
}
// 手输数字在 change（失焦/回车）时提交并夹到合法范围；同时回写输入框，避免夹值后显示仍是越界数字。
function commitNumber(event: Event, id: string, current: number, min: number, max?: number): void {
  const input = event.target as HTMLInputElement
  const n = Number(input.value)
  const next = input.value.trim() === '' || !Number.isFinite(n) ? current : clamp(n, min, max)
  store.setField(id, next)
  input.value = String(next)
}
function onTtlInput(event: Event): void {
  commitNumber(event, TTL, ttl.value, LIMITS.ttl.min)
}
function onCleanupInput(event: Event): void {
  commitNumber(event, CLEANUP, cleanup.value, LIMITS.cleanup.min, LIMITS.cleanup.max)
}
function stepCleanup(delta: number): void {
  store.setField(CLEANUP, clamp(cleanup.value + delta, LIMITS.cleanup.min, LIMITS.cleanup.max))
}
function onIntervalInput(event: Event): void {
  commitNumber(event, INTERVAL, interval.value, LIMITS.interval.min, LIMITS.interval.max)
}
// GB 输入允许小数，夹值后换算回字节写入 store。
function commitGb(event: Event, id: string, currentBytes: number, min: number, max: number): void {
  const input = event.target as HTMLInputElement
  const n = Number(input.value)
  const gb =
    input.value.trim() === '' || !Number.isFinite(n)
      ? currentBytes / GIB
      : Math.min(max, Math.max(min, n))
  const bytes = Math.round(gb * GIB)
  store.setField(id, bytes)
  input.value = gbText(bytes)
}
function onSpoolMaxInput(event: Event): void {
  commitGb(event, SPOOL_MAX, spoolMax.value, LIMITS.spoolMaxGb.min, LIMITS.spoolMaxGb.max)
}
function onSpoolFreeInput(event: Event): void {
  commitGb(event, SPOOL_FREE, spoolFree.value, LIMITS.spoolFreeGb.min, LIMITS.spoolFreeGb.max)
}
</script>

<template>
  <div class="rapid-tune">
    <div class="rapid-tune-tile is-wide" data-tuning="concurrency">
      <div class="rapid-tune-head">
        <label class="rapid-tune-label" :for="CONCURRENCY">批量并发</label>
        <span class="rapid-tune-value">{{ concurrency }}<small> 路</small></span>
      </div>
      <input
        :id="CONCURRENCY"
        class="rapid-tune-range"
        type="range"
        :min="LIMITS.concurrency.min"
        :max="LIMITS.concurrency.max"
        step="1"
        :value="concurrency"
        :style="{ '--fill': String(fillRatio) }"
        :aria-valuetext="`${concurrency} 路并发`"
        @input="onConcurrency"
      />
      <div class="rapid-tune-scale" aria-hidden="true">
        <span
          v-for="n in SCALE"
          :key="n"
          :class="{ 'is-on': n <= concurrency, 'is-current': n === concurrency }"
          >{{ n }}</span
        >
      </div>
      <p class="rapid-tune-hint">
        批量与目录任务同时处理的文件数。并发越高越快，也更容易触发网盘限流。
      </p>
    </div>

    <div class="rapid-tune-tile" data-tuning="ttl">
      <div class="rapid-tune-head">
        <span class="rapid-tune-label">临时资源保留</span>
        <span class="rapid-tune-value">{{ formatDuration(ttl) }}</span>
      </div>
      <div class="rapid-tune-chips" role="group" aria-label="临时资源保留预设">
        <button
          v-for="preset in TTL_PRESETS"
          :key="preset.seconds"
          type="button"
          class="rapid-tune-chip"
          :data-ttl="preset.seconds"
          :aria-pressed="ttl === preset.seconds ? 'true' : 'false'"
          @click="store.setField(TTL, preset.seconds)"
        >
          {{ preset.label }}
        </button>
      </div>
      <div class="rapid-tune-custom">
        <label :for="TTL">自定义</label>
        <span class="rapid-tune-numbox">
          <input
            :id="TTL"
            type="number"
            inputmode="numeric"
            :min="LIMITS.ttl.min"
            step="60"
            :value="ttl"
            @change="onTtlInput"
          />
          <span aria-hidden="true">秒</span>
        </span>
      </div>
      <p class="rapid-tune-hint">来源侧临时保存的副本到期后由后台清理，至少 60&nbsp;秒。</p>
    </div>

    <div class="rapid-tune-tile" data-tuning="cleanup">
      <div class="rapid-tune-head">
        <span class="rapid-tune-label">后台清理</span>
        <span class="rapid-tune-value is-compact">{{ cleanupLabel }}</span>
      </div>
      <div class="rapid-tune-chips" role="group" aria-label="清理间隔预设">
        <button
          v-for="preset in INTERVAL_PRESETS"
          :key="preset.seconds"
          type="button"
          class="rapid-tune-chip"
          :data-interval="preset.seconds"
          :aria-pressed="interval === preset.seconds ? 'true' : 'false'"
          @click="store.setField(INTERVAL, preset.seconds)"
        >
          {{ preset.label }}
        </button>
      </div>
      <div class="rapid-tune-custom">
        <label :for="INTERVAL">间隔</label>
        <span class="rapid-tune-numbox">
          <input
            :id="INTERVAL"
            type="number"
            inputmode="numeric"
            :min="LIMITS.interval.min"
            :max="LIMITS.interval.max"
            :value="interval"
            @change="onIntervalInput"
          />
          <span aria-hidden="true">秒</span>
        </span>
        <label :for="CLEANUP">每轮</label>
        <div class="rapid-tune-stepper">
          <button
            type="button"
            data-action="cleanup-dec"
            aria-label="减少清理批大小"
            :disabled="cleanup <= LIMITS.cleanup.min"
            @click="stepCleanup(-1)"
          >
            −
          </button>
          <input
            :id="CLEANUP"
            type="number"
            inputmode="numeric"
            :min="LIMITS.cleanup.min"
            :max="LIMITS.cleanup.max"
            :value="cleanup"
            @change="onCleanupInput"
          />
          <button
            type="button"
            data-action="cleanup-inc"
            aria-label="增加清理批大小"
            :disabled="cleanup >= LIMITS.cleanup.max"
            @click="stepCleanup(1)"
          >
            +
          </button>
        </div>
      </div>
      <p class="rapid-tune-hint">
        每隔一段时间回收到期的临时副本与缓存，每轮最多处理的数量 1–500。
      </p>
    </div>

    <div class="rapid-tune-tile is-wide" data-tuning="spool">
      <div class="rapid-tune-head">
        <span class="rapid-tune-label">本地缓存</span>
        <span class="rapid-tune-value is-compact">{{ spoolLabel }}</span>
      </div>
      <div class="rapid-tune-split">
        <div class="rapid-tune-group">
          <span class="rapid-tune-sub">缓存上限</span>
          <div class="rapid-tune-chips" role="group" aria-label="缓存上限预设">
            <button
              v-for="gb in SPOOL_PRESETS_GB"
              :key="gb"
              type="button"
              class="rapid-tune-chip"
              :data-spool="gb"
              :aria-pressed="spoolMax === gb * GIB ? 'true' : 'false'"
              @click="store.setField(SPOOL_MAX, gb * GIB)"
            >
              {{ gb }} GB
            </button>
          </div>
          <div class="rapid-tune-custom">
            <label :for="SPOOL_MAX">自定义</label>
            <span class="rapid-tune-numbox">
              <input
                :id="SPOOL_MAX"
                type="number"
                inputmode="decimal"
                :min="LIMITS.spoolMaxGb.min"
                step="any"
                :value="gbText(spoolMax)"
                @change="onSpoolMaxInput"
              />
              <span aria-hidden="true">GB</span>
            </span>
          </div>
        </div>
        <div class="rapid-tune-group">
          <span class="rapid-tune-sub">磁盘预留</span>
          <div class="rapid-tune-custom">
            <label :for="SPOOL_FREE">至少保留</label>
            <span class="rapid-tune-numbox">
              <input
                :id="SPOOL_FREE"
                type="number"
                inputmode="decimal"
                :min="LIMITS.spoolFreeGb.min"
                step="any"
                :value="gbText(spoolFree)"
                @change="onSpoolFreeInput"
              />
              <span aria-hidden="true">GB</span>
            </span>
          </div>
        </div>
      </div>
      <p class="rapid-tune-hint">
        来源没有 SHA1
        或秒传未命中时，文件会先下载到服务器本地缓存再上传。所有任务合计超过上限、或磁盘剩余会低于预留值时，任务会明确失败，不会把磁盘写满。
      </p>
    </div>
  </div>
</template>

<style scoped>
.rapid-tune {
  --thumb: 20px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.rapid-tune-tile {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border-radius: 14px;
  background: var(--surface-2);
  border: 1px solid var(--border);
}
.rapid-tune-tile.is-wide {
  grid-column: 1 / -1;
}
.rapid-tune-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.rapid-tune-label {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text-strong);
}
.rapid-tune-value {
  font-size: 20px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--accent-text);
  white-space: nowrap;
}
.rapid-tune-value.is-compact {
  font-size: var(--fs-lg);
}
/* 本地缓存：上限与预留两组并排，窄屏竖排。 */
.rapid-tune-split {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 16px;
}
.rapid-tune-group {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rapid-tune-sub {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
}
.rapid-tune-value small {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
}
.rapid-tune-hint {
  margin-top: auto;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
  text-wrap: pretty;
}
/* 并发滑杆：输入框本身就是 6px 轨道，背景渐变画出填充；填充终点 = thumb 中心。 */
.rapid-tune-range {
  appearance: none;
  -webkit-appearance: none;
  width: 100%;
  height: 6px;
  margin: 7px 0;
  border-radius: 3px;
  cursor: pointer;
  background:
    linear-gradient(90deg, var(--accent), var(--accent-2)) 0 0 /
      calc(var(--thumb) / 2 + (100% - var(--thumb)) * var(--fill)) 100% no-repeat,
    color-mix(in srgb, var(--text) 12%, transparent);
}
.rapid-tune-range::-moz-range-track {
  background: transparent;
}
.rapid-tune-range::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: var(--thumb);
  height: var(--thumb);
  border-radius: 50%;
  background: #fff;
  border: 3px solid var(--accent);
  box-shadow: 0 2px 10px var(--accent-glow);
  transition: transform var(--motion-fast) var(--easing);
}
.rapid-tune-range::-moz-range-thumb {
  box-sizing: border-box;
  width: var(--thumb);
  height: var(--thumb);
  border-radius: 50%;
  background: #fff;
  border: 3px solid var(--accent);
  box-shadow: 0 2px 10px var(--accent-glow);
}
.rapid-tune-range:hover::-webkit-slider-thumb,
.rapid-tune-range:active::-webkit-slider-thumb {
  transform: scale(1.1);
}
.rapid-tune-range:focus-visible {
  outline: none;
}
.rapid-tune-range:focus-visible::-webkit-slider-thumb {
  box-shadow:
    0 0 0 4px color-mix(in srgb, var(--accent) 30%, transparent),
    0 2px 10px var(--accent-glow);
}
.rapid-tune-range:focus-visible::-moz-range-thumb {
  box-shadow:
    0 0 0 4px color-mix(in srgb, var(--accent) 30%, transparent),
    0 2px 10px var(--accent-glow);
}
/* 刻度：首尾刻度中心与 thumb 在 min/max 时的中心对齐。 */
.rapid-tune-scale {
  display: flex;
  justify-content: space-between;
  margin-top: -4px;
}
.rapid-tune-scale span {
  width: var(--thumb);
  text-align: center;
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
  color: var(--text-faint);
  opacity: 0.55;
}
.rapid-tune-scale span.is-on {
  opacity: 1;
}
.rapid-tune-scale span.is-current {
  color: var(--accent-text);
  font-weight: 700;
}
/* TTL 预设 + 自定义 */
.rapid-tune-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.rapid-tune-chip {
  height: 30px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
  border: 1px solid var(--border);
  background: var(--surface-1);
  transition:
    color var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.rapid-tune-chip:hover {
  color: var(--text);
  border-color: var(--border-strong);
}
.rapid-tune-chip[aria-pressed='true'] {
  color: var(--accent-text);
  border-color: color-mix(in srgb, var(--accent) 55%, transparent);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.rapid-tune-chip:focus-visible,
.rapid-tune-stepper button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-tune-custom {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.rapid-tune-numbox {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 10px;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  transition: border-color var(--motion-fast) var(--easing);
}
.rapid-tune-numbox:focus-within {
  border-color: var(--accent);
}
.rapid-tune-numbox input,
.rapid-tune-stepper input {
  border: 0;
  background: transparent;
  color: var(--text-strong);
  font-size: var(--fs-base);
  font-variant-numeric: tabular-nums;
  -moz-appearance: textfield;
  appearance: textfield;
}
.rapid-tune-numbox input {
  width: 72px;
}
.rapid-tune-numbox input:focus,
.rapid-tune-stepper input:focus {
  outline: none;
}
.rapid-tune-numbox input::-webkit-inner-spin-button,
.rapid-tune-numbox input::-webkit-outer-spin-button,
.rapid-tune-stepper input::-webkit-inner-spin-button,
.rapid-tune-stepper input::-webkit-outer-spin-button {
  -webkit-appearance: none;
  margin: 0;
}

/* 清理批大小步进器 */
.rapid-tune-stepper {
  display: inline-flex;
  align-items: stretch;
  align-self: flex-start;
  height: 38px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  overflow: hidden;
  transition: border-color var(--motion-fast) var(--easing);
}
.rapid-tune-stepper:focus-within {
  border-color: var(--accent);
}
.rapid-tune-stepper button {
  width: 38px;
  font-size: 18px;
  line-height: 1;
  color: var(--muted);
  transition:
    color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.rapid-tune-stepper button:hover:not(:disabled) {
  color: var(--text-strong);
  background: var(--surface-3);
}
.rapid-tune-stepper button:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.rapid-tune-stepper input {
  width: 64px;
  text-align: center;
  font-size: var(--fs-md);
  font-weight: 600;
  border-left: 1px solid var(--border);
  border-right: 1px solid var(--border);
}

@media (max-width: 720px) {
  .rapid-tune,
  .rapid-tune-split {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
