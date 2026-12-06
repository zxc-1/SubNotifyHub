<script setup lang="ts">
// features/subscriptions/components/QualityPolicy.vue —— 订阅的质量设置（自定义时显示）
// 最低分辨率；排除项（点技术标签 + 普通关键词）；分辨率、HDR、编码的优先顺序（上下移动，关掉的不参与排序）；
// 六个评分开关。没开评分（legacy_scoring 为 null）时按默认顺序显示，调了顺序或开关才写上评分设置。
import { computed } from 'vue'
import OrderedToggleList, {
  type ToggleItem,
} from '@/features/media/components/OrderedToggleList.vue'
import type { LegacyQualityScoring, SubscriptionQuality } from '@/types/media'
import {
  EXCLUDABLE,
  SCORING_FACTORS,
  fullFactors,
  isExcluded,
  priorityItems,
  replaceKeywords,
  splitExclusions,
  toggleExclusion,
  type QualityComponent,
  type ScoringFactor,
} from '../qualityPolicy'

const props = withDefaults(defineProps<{ modelValue: SubscriptionQuality; disabled?: boolean }>(), {
  disabled: false,
})
const emit = defineEmits<{ 'update:modelValue': [quality: SubscriptionQuality] }>()

const RESOLUTIONS = [
  { value: '', label: '不限' },
  { value: '480p', label: '480p' },
  { value: '720p', label: '720p' },
  { value: '1080p', label: '1080p' },
  { value: '2160p', label: '2160p（4K）' },
]
const GROUPS: Array<{ key: QualityComponent; label: string }> = [
  { key: 'resolution', label: '分辨率' },
  { key: 'hdr', label: 'HDR' },
  { key: 'video_codec', label: '编码' },
]
const PRIORITY_FIELD: Record<QualityComponent, keyof LegacyQualityScoring> = {
  resolution: 'resolution_priority',
  hdr: 'hdr_priority',
  video_codec: 'codec_priority',
}

const legacy = computed(() => props.modelValue.legacy_scoring ?? null)
const keywordsText = computed(() =>
  splitExclusions(props.modelValue.excluded_keywords).keywords.join(', '),
)
const factors = computed(() => fullFactors(legacy.value?.scoring_factors))

function orderOf(component: QualityComponent): ToggleItem[] {
  const existing = legacy.value
    ? ((legacy.value[PRIORITY_FIELD[component]] as string[] | undefined) ?? [])
    : undefined
  return priorityItems(existing, component).map((item) => ({ ...item, id: item.label }))
}

function update(patch: Partial<SubscriptionQuality>): void {
  emit('update:modelValue', { ...props.modelValue, ...patch })
}

function scoring(
  orders: Partial<Record<QualityComponent, ToggleItem[]>>,
  nextFactors: Record<ScoringFactor, boolean>,
): LegacyQualityScoring {
  const pick = (component: QualityComponent) =>
    (orders[component] ?? orderOf(component)).filter((i) => i.enabled).map((i) => i.label)
  return {
    resolution_priority: pick('resolution'),
    hdr_priority: pick('hdr'),
    codec_priority: pick('video_codec'),
    scoring_factors: nextFactors,
  }
}

function onMinResolution(event: Event): void {
  const value = (event.target as HTMLSelectElement).value
  update({ min_resolution: value || null })
}

function onExclude(label: string): void {
  update({ excluded_keywords: toggleExclusion(props.modelValue.excluded_keywords, label) })
}

function onKeywords(event: Event): void {
  const plain = (event.target as HTMLInputElement).value
    .split(/[,，、]/)
    .map((k) => k.trim())
    .filter(Boolean)
  update({ excluded_keywords: replaceKeywords(props.modelValue.excluded_keywords, plain) })
}

function onOrder(component: QualityComponent, items: ToggleItem[]): void {
  update({ legacy_scoring: scoring({ [component]: items }, factors.value) })
}

function onFactor(key: ScoringFactor, event: Event): void {
  const checked = (event.target as HTMLInputElement).checked
  update({ legacy_scoring: scoring({}, { ...factors.value, [key]: checked }) })
}
</script>

<template>
  <div class="qp">
    <label class="qp-field">
      <span class="qp-label">最低分辨率</span>
      <select
        class="m-select"
        data-field="min_resolution"
        :value="modelValue.min_resolution ?? ''"
        :disabled="disabled"
        @change="onMinResolution"
      >
        <option v-for="r in RESOLUTIONS" :key="r.value" :value="r.value">{{ r.label }}</option>
      </select>
    </label>

    <div class="qp-block">
      <span class="qp-label">排除</span>
      <div
        v-for="group in GROUPS"
        :key="group.key"
        class="qp-chips"
        :aria-label="`排除${group.label}`"
        role="group"
      >
        <span class="qp-sub">{{ group.label }}</span>
        <button
          v-for="label in EXCLUDABLE[group.key]"
          :key="label"
          type="button"
          class="qp-chip"
          :class="{ 'is-on': isExcluded(modelValue.excluded_keywords, label) }"
          :aria-pressed="isExcluded(modelValue.excluded_keywords, label)"
          :data-exclude="label"
          :disabled="disabled"
          @click="onExclude(label)"
        >
          {{ label }}
        </button>
      </div>
      <label class="qp-keywords">
        <span class="qp-sub">关键词</span>
        <input
          class="m-input"
          data-field="keywords"
          :value="keywordsText"
          :disabled="disabled"
          placeholder="例如 预告, 花絮（用逗号分开）"
          @input="onKeywords"
        />
      </label>
    </div>

    <div class="qp-block">
      <span class="qp-label">优先顺序</span>
      <p v-if="!legacy" class="qp-note" data-test="scoring-default">
        现在按默认规则打分；调了顺序或下面的开关，就按这里的设置算。
      </p>
      <p v-else class="qp-note">关掉的标签不参与排序，只拿低分。</p>
      <div class="qp-orders">
        <div v-for="group in GROUPS" :key="group.key" class="qp-order" :data-order="group.key">
          <span class="qp-sub">{{ group.label }}</span>
          <OrderedToggleList
            :model-value="orderOf(group.key)"
            :label="`${group.label}优先顺序`"
            :disabled="disabled"
            @update:model-value="onOrder(group.key, $event)"
          />
        </div>
      </div>
    </div>

    <div class="qp-block">
      <span class="qp-label">评分开关</span>
      <div class="qp-factors">
        <label v-for="f in SCORING_FACTORS" :key="f.key" class="qp-factor">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            :data-factor="f.key"
            :checked="factors[f.key]"
            :disabled="disabled"
            @change="onFactor(f.key, $event)"
          />
          {{ f.label }}
        </label>
      </div>
    </div>
  </div>
</template>

<style scoped>
.qp {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.qp-field,
.qp-keywords {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.qp-keywords input {
  flex: 1;
  min-width: 200px;
}
.qp-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.qp-label {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text);
}
.qp-sub {
  min-width: 52px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.qp-note {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.qp-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.qp-chip {
  height: 26px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  color: var(--m-text-2);
  font: inherit;
  font-size: var(--fs-xs);
  cursor: pointer;
}
.qp-chip.is-on {
  color: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 55%, transparent);
  background: color-mix(in srgb, var(--state-error) 12%, transparent);
  text-decoration: line-through;
}
.qp-orders {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
}
.qp-order {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.qp-factors {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
}
.qp-factor {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
</style>
