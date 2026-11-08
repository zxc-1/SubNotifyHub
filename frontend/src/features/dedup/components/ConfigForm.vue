<script setup lang="ts">
// features/dedup/components/ConfigForm.vue —— 监控配置卡（启用 + 策略 + 阈值，带 dirty）
// 旧版蓝本：static/admin_dedup/src/pages/monitor/configForm.js

import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import CardShell from '@/components/CardShell.vue'
import Icon from '@/components/Icon.vue'
import { useDedupStore } from '../store'
import type { MonitorConfig } from '../api'
import { deepClone } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { monitor } = storeToRefs(store)

interface FormState {
  enabled: boolean
  strategy: 'notify' | 'merge' | 'keep_best' | 'pending'
  score_threshold: number
}

const STRATEGIES: Array<{ value: FormState['strategy']; label: string; desc: string }> = [
  { value: 'notify', label: '仅通知', desc: '发现重复时只发 Telegram 通知，不做处理' },
  { value: 'merge', label: '自动合并', desc: '同作品自动合入同组' },
  { value: 'keep_best', label: '自动留最佳', desc: '保留评分高的版本，其余进待清理' },
  { value: 'pending', label: '加入待确认', desc: '不直接处理，进入待确认队列' },
]

const initial = ref<FormState>({ enabled: false, strategy: 'notify', score_threshold: 0.8 })
const current = ref<FormState>({ ...initial.value })
const saving = ref(false)

function readFromConfig(cfg: MonitorConfig | null): FormState {
  return {
    enabled: !!cfg?.enabled,
    strategy: (cfg?.strategy ?? 'notify') as FormState['strategy'],
    score_threshold: typeof cfg?.score_threshold === 'number' ? cfg.score_threshold : 0.8,
  }
}

watch(
  () => monitor.value.config,
  (cfg) => {
    const s = readFromConfig(cfg)
    initial.value = s
    current.value = { ...s }
  },
  { immediate: true },
)

// 配置没加载成功时表单里只有默认值，此时保存会把默认值写回后端、覆盖真实配置，所以整表锁住。
const loaded = computed(() => !!monitor.value.config)

const dirty = computed(() => {
  return (
    current.value.enabled !== initial.value.enabled ||
    current.value.strategy !== initial.value.strategy ||
    Math.abs(current.value.score_threshold - initial.value.score_threshold) > 1e-6
  )
})

const strategyDesc = computed(
  () => STRATEGIES.find((s) => s.value === current.value.strategy)?.desc ?? '',
)

const thresholdTenths = computed(() => Math.round(current.value.score_threshold * 10 * 10) / 10)
const rangePct = computed(() => `${(thresholdTenths.value / 10) * 100}%`)

function onSlider(e: Event): void {
  const v = parseFloat((e.target as HTMLInputElement).value || '0')
  current.value.score_threshold = v / 10
}

async function onSave(): Promise<void> {
  if (!loaded.value || !dirty.value || saving.value) return
  saving.value = true
  try {
    const next: MonitorConfig = {
      ...(monitor.value.config ?? { enabled: false }),
      enabled: current.value.enabled,
      strategy: current.value.strategy,
      score_threshold: current.value.score_threshold,
    }
    const r = await store.saveMonitorConfig(next)
    if (r.ok) toast.success('监控配置已保存')
    else toast.error(`保存失败：${r.detail ?? ''}`)
  } finally {
    saving.value = false
  }
}

function onReset(): void {
  current.value = deepClone(initial.value)
}

onMounted(() => {
  if (!monitor.value.config) void store.loadMonitorConfig()
})
</script>

<template>
  <div class="monitor-config-form">
    <CardShell>
      <template #title>
        <Icon name="settings" />
        <span>监控配置</span>
      </template>
      <template #actions>
        <span v-show="dirty" class="mc-dirty" id="mc-dirty">有未保存改动</span>
      </template>

      <p v-if="!loaded" class="mc-unloaded" role="status">
        {{ monitor.error ? '监控配置加载失败，暂不能修改。' : '正在加载监控配置…' }}
        <button
          v-if="monitor.error"
          type="button"
          class="btn btn-ghost btn-sm"
          @click="store.loadMonitorConfig()"
        >
          重试
        </button>
      </p>
      <div class="mc-row">
        <label class="form-check">
          <input
            type="checkbox"
            id="mc-enabled"
            :disabled="!loaded"
            :checked="current.enabled"
            @change="current.enabled = ($event.target as HTMLInputElement).checked"
          />
          <span>启用入库重复检测</span>
        </label>
      </div>
      <div class="form-field" style="margin-top: 14px">
        <label class="form-label">自动处理策略</label>
        <div class="seg" id="mc-strategy">
          <button
            v-for="s in STRATEGIES"
            :key="s.value"
            type="button"
            class="seg-item"
            :class="{ active: current.strategy === s.value }"
            :data-value="s.value"
            :title="s.desc"
            :disabled="!loaded"
            @click="current.strategy = s.value"
          >
            {{ s.label }}
          </button>
        </div>
        <span class="form-hint" id="mc-strategy-desc">{{ strategyDesc }}</span>
      </div>
      <div class="form-field" style="margin-top: 14px">
        <label class="form-label">
          评分差阈值
          <span style="color: var(--accent-text); font-weight: 600" id="mc-th-text">
            {{ thresholdTenths.toFixed(1) }}
          </span>
          / 10
        </label>
        <input
          type="range"
          class="form-range"
          id="mc-threshold"
          min="0"
          max="10"
          step="0.5"
          :value="thresholdTenths"
          :disabled="!loaded"
          :style="{ '--range-pct': rangePct }"
          @input="onSlider"
        />
        <span class="form-hint">
          新文件评分高出旧版超过该阈值时，才视为"更优"。阈值越高越严格。
        </span>
      </div>
      <div class="mc-actions">
        <button
          class="btn btn-ghost btn-sm"
          id="mc-reset"
          type="button"
          :disabled="!dirty || saving"
          @click="onReset"
        >
          还原
        </button>
        <button
          class="btn btn-primary btn-sm"
          id="mc-save"
          type="button"
          :disabled="!loaded || !dirty || saving"
          @click="onSave"
        >
          {{ saving ? '保存中…' : '保存配置' }}
        </button>
      </div>
    </CardShell>
  </div>
</template>

<style scoped>
/* 监控配置卡私有样式（原 dedup.css monitor 段 .monitor-config-form / .mc-* / .seg 覆盖迁入，去 .legacy-page-dedup 前缀）。
   .seg / .seg-item 原子基础样式留全局 dedup.css，此处仅 monitor 专属覆盖；slot 内容属本组件作用域，scoped 生效。 */
.monitor-config-form {
  width: 100%;
}
.monitor-config-form .mc-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 0;
}
.monitor-config-form .mc-unloaded {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 0 0 10px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 10%, transparent);
}
.monitor-config-form .mc-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 18px;
}
.monitor-config-form .mc-dirty {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--fs-sm);
  color: var(--state-warning);
  padding: 2px 8px;
  background: rgba(245, 158, 11, 0.12);
  border-radius: var(--radius-pill);
}
/* 4 项策略在 360px 侧栏挤不下会乱换行，改 2×2 网格：整齐、点击区等宽 */
.monitor-config-form .seg {
  width: 100%;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
}
.monitor-config-form .seg-item {
  min-width: 0;
}
/* seg-item 分段控件项 + form-range 范围滑块私有样式（从 dedup.css 迁入，去 .legacy-page-dedup 前缀）。
   .seg 容器留全局（DedupTabSeg 共享）。:root[light] .seg-item.active scoped 后 data-v 落在目标元素。 */
.seg-item {
  height: 28px;
  padding: 0 12px;
  border-radius: 6px;
  font-size: var(--fs-base);
  color: var(--muted);
  transition: all var(--motion-fast) var(--easing);
}
.seg-item:hover {
  color: var(--text);
}
.seg-item.active {
  background: var(--surface-1);
  color: var(--text);
  box-shadow: var(--shadow-sm);
}
:root[data-theme='light'] .seg-item.active {
  background: #fff;
}
.form-range {
  width: 100%;
  height: 24px;
  -webkit-appearance: none;
  appearance: none;
  background: transparent;
  cursor: pointer;
}
.form-range::-webkit-slider-runnable-track {
  height: 4px;
  border-radius: 2px;
  background: linear-gradient(
    to right,
    var(--accent),
    var(--accent2) var(--range-pct, 50%),
    rgba(255, 255, 255, 0.1) var(--range-pct, 50%)
  );
}
.form-range::-moz-range-track {
  height: 4px;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.1);
}
.form-range::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 16px;
  height: 16px;
  margin-top: -6px;
  border-radius: 50%;
  background: #fff;
  border: 2px solid var(--accent);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.3);
}
.form-range::-moz-range-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  border: 2px solid var(--accent);
}
</style>
