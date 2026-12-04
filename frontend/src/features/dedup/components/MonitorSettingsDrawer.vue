<script setup lang="ts">
// features/dedup/components/MonitorSettingsDrawer.vue —— 入库监控设置（启用 / 发现重复时怎么办 / 推荐阈值）
// 配置没加载成功时整表锁住：表单里只有默认值，保存会把默认值写回后端、覆盖真实配置。
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import Drawer from '@/components/Drawer.vue'
import { useToast } from '@/composables/useToast'
import { useDedupStore } from '../store'
import type { MonitorConfig, MonitorStrategy } from '../api'
import { STRATEGIES, thresholdPoints } from '../monitorView'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const store = useDedupStore()
const toast = useToast()
const { monitor } = storeToRefs(store)

interface FormState {
  enabled: boolean
  strategy: MonitorStrategy
  score_threshold: number
}

function readFromConfig(cfg: MonitorConfig | null): FormState {
  return {
    enabled: !!cfg?.enabled,
    strategy: cfg?.strategy ?? 'notify',
    score_threshold: typeof cfg?.score_threshold === 'number' ? cfg.score_threshold : 0.8,
  }
}

const initial = ref<FormState>(readFromConfig(null))
const current = ref<FormState>({ ...initial.value })
const saving = ref(false)

function resetFromConfig(): void {
  initial.value = readFromConfig(monitor.value.config)
  current.value = { ...initial.value }
}
// 配置加载 / 保存后、每次打开抽屉时都从已保存的配置重来，关掉抽屉不留半截改动
watch(() => monitor.value.config, resetFromConfig, { immediate: true })
watch(
  () => props.open,
  (open) => {
    if (open) resetFromConfig()
  },
)

const loaded = computed(() => !!monitor.value.config)
const dirty = computed(
  () =>
    current.value.enabled !== initial.value.enabled ||
    current.value.strategy !== initial.value.strategy ||
    Math.abs(current.value.score_threshold - initial.value.score_threshold) > 1e-6,
)
// 滑块用「分」：0–10 分、步长 0.5；score_threshold = 分 / 10
const thresholdTenths = computed(() => Math.round(current.value.score_threshold * 100) / 10)
const fillPct = computed(() => `${thresholdTenths.value * 10}%`)

function onSlider(e: Event): void {
  current.value.score_threshold = parseFloat((e.target as HTMLInputElement).value || '0') / 10
}

async function onSave(): Promise<void> {
  if (!loaded.value || !dirty.value || saving.value) return
  saving.value = true
  try {
    const next: MonitorConfig = { ...(monitor.value.config ?? { enabled: false }), ...current.value }
    const r = await store.saveMonitorConfig(next)
    if (r.ok) {
      toast.success('监控设置已保存')
      emit('close')
    } else {
      toast.error(`保存失败：${r.detail ?? ''}`)
    }
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Drawer :open="open" width="480px" mobile="fullscreen" :dismissible="!saving" @close="emit('close')">
    <template #hero="{ titleId }">
      <div class="ms-hero">
        <h2 :id="titleId">监控设置</h2>
        <p>Emby 有新文件入库时，检查它是否与库里已有版本重复</p>
      </div>
    </template>

    <p v-if="!loaded" class="ms-unloaded" role="status">
      <span>{{ monitor.configError ? `监控设置加载失败，暂不能修改。${monitor.configError}` : '正在加载监控设置…' }}</span>
      <button v-if="monitor.configError" type="button" class="m-btn m-btn-sm m-btn-glass" @click="store.loadMonitorConfig()">重试</button>
    </p>

    <label class="ms-toggle" :class="{ 'is-disabled': !loaded }">
      <span class="ms-toggle-text">
        <b>启用入库重复检测</b>
        <small>关闭后新入库不再检查</small>
      </span>
      <input id="mc-enabled" v-model="current.enabled" type="checkbox" role="switch" :disabled="!loaded" />
      <span class="ms-switch" aria-hidden="true"><i /></span>
    </label>

    <h4 class="ms-section" id="mc-strategy-label">发现重复时</h4>
    <div class="ms-options" id="mc-strategy" role="radiogroup" aria-labelledby="mc-strategy-label">
      <label v-for="s in STRATEGIES" :key="s.value" class="ms-option" :class="{ 'is-on': current.strategy === s.value, 'is-disabled': !loaded }">
        <input v-model="current.strategy" type="radio" name="mc-strategy" :value="s.value" :data-value="s.value" :disabled="!loaded" />
        <span class="ms-radio" aria-hidden="true" />
        <span class="ms-option-text">
          <b>{{ s.label }}</b>
          <small>{{ s.desc }}</small>
        </span>
      </label>
    </div>
    <p class="ms-note">四种策略都只更新监控记录，不会移动或删除文件。要释放空间，到「重复清理」里清理。</p>

    <h4 class="ms-section">推荐阈值</h4>
    <div class="ms-slider">
      <input
        id="mc-threshold"
        type="range"
        min="0"
        max="10"
        step="0.5"
        aria-label="推荐阈值（分）"
        :value="thresholdTenths"
        :disabled="!loaded"
        :style="{ '--fill': fillPct }"
        @input="onSlider"
      />
      <span id="mc-th-text" class="ms-slider-value m-num">{{ thresholdPoints(current.score_threshold) }}</span>
    </div>
    <p class="ms-note">质量分满分 100。新入库的版本与已有版本相差超过这个分数时，Telegram 通知里会建议保留分高的版本；没超过就建议你来确认。</p>
    <p v-if="current.strategy !== 'notify'" class="ms-note ms-th-idle">当前策略不发 Telegram 通知，这个阈值暂不生效。</p>

    <template #footer>
      <div class="ms-foot">
        <span v-show="dirty" id="mc-dirty" class="ms-dirty">有未保存的改动</span>
        <span class="ms-spacer" />
        <button id="mc-reset" type="button" class="m-btn m-btn-ghost" :disabled="!dirty || saving" @click="resetFromConfig">还原</button>
        <button id="mc-save" type="button" class="m-btn m-btn-primary" :disabled="!loaded || !dirty || saving" @click="onSave">{{ saving ? '保存中…' : '保存' }}</button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
.ms-hero {
  padding: 22px 56px 18px 22px;
}
.ms-hero h2 {
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--m-text);
}
.ms-hero p {
  margin-top: 4px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ms-unloaded {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 0 0 14px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 10%, transparent);
}
.ms-section {
  margin: 24px 0 10px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-3);
}
.ms-note {
  margin: 10px 2px 0;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--m-text-3);
}
.ms-th-idle {
  margin-top: 6px;
  color: var(--state-warning);
}

/* ===== 开关：原生 checkbox 保留可访问性与键盘操作，视觉交给 .ms-switch ===== */
.ms-toggle {
  position: relative;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 4px 0;
  cursor: pointer;
}
.ms-toggle.is-disabled,
.ms-option.is-disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.ms-toggle-text {
  flex: 1;
  min-width: 0;
}
.ms-toggle-text b,
.ms-option-text b {
  display: block;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.ms-toggle-text small,
.ms-option-text small {
  display: block;
  margin-top: 2px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ms-toggle input,
.ms-option input {
  position: absolute;
  opacity: 0;
  width: 1px;
  height: 1px;
  pointer-events: none;
}
.ms-switch {
  position: relative;
  flex-shrink: 0;
  width: 36px;
  height: 22px;
  border-radius: 999px;
  background: var(--m-line-2);
  transition: background var(--motion) var(--easing);
}
.ms-switch i {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.35);
  transition: transform var(--motion) var(--easing);
}
.ms-toggle input:checked + .ms-switch {
  background: linear-gradient(135deg, var(--accent-2), var(--accent));
}
.ms-toggle input:checked + .ms-switch i {
  transform: translateX(14px);
}
.ms-toggle input:focus-visible + .ms-switch,
.ms-option input:focus-visible + .ms-radio {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

/* ===== 策略：单选卡片 ===== */
.ms-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ms-option {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  cursor: pointer;
  transition:
    border-color var(--motion) var(--easing),
    background var(--motion) var(--easing);
}
.ms-option:hover:not(.is-disabled) {
  border-color: var(--m-line-2);
}
.ms-option.is-on {
  border-color: color-mix(in srgb, var(--state-success) 42%, transparent);
  background: color-mix(in srgb, var(--state-success) 6%, transparent);
}
.ms-radio {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  margin-top: 2px;
  border-radius: 50%;
  border: 1.5px solid var(--m-line-2);
}
.ms-option input:checked + .ms-radio {
  border-color: var(--state-success);
}
.ms-option input:checked + .ms-radio::after {
  content: '';
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-success);
  box-shadow: 0 0 8px var(--state-success);
}
.ms-option-text {
  min-width: 0;
}

/* ===== 阈值滑块 ===== */
.ms-slider {
  display: flex;
  align-items: center;
  gap: 14px;
}
.ms-slider input {
  flex: 1;
  height: 22px;
  margin: 0;
  -webkit-appearance: none;
  appearance: none;
  background: transparent;
  cursor: pointer;
}
.ms-slider input:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}
.ms-slider input::-webkit-slider-runnable-track {
  height: 4px;
  border-radius: 4px;
  background: linear-gradient(90deg, var(--accent), var(--accent-2) var(--fill, 50%), var(--m-fill-3) var(--fill, 50%));
}
.ms-slider input::-moz-range-track {
  height: 4px;
  border-radius: 4px;
  background: var(--m-fill-3);
}
.ms-slider input::-moz-range-progress {
  height: 4px;
  border-radius: 4px;
  background: linear-gradient(90deg, var(--accent), var(--accent-2));
}
.ms-slider input::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 16px;
  height: 16px;
  margin-top: -6px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.45);
}
.ms-slider input::-moz-range-thumb {
  width: 16px;
  height: 16px;
  border: 0;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.45);
}
.ms-slider input:focus-visible::-webkit-slider-thumb {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.ms-slider-value {
  min-width: 44px;
  text-align: right;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
}

/* ===== 底栏 ===== */
.ms-foot {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
}
.ms-spacer {
  flex: 1;
}
.ms-dirty {
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
</style>
