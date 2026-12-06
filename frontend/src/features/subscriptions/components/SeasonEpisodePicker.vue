<script setup lang="ts">
// features/subscriptions/components/SeasonEpisodePicker.vue —— 新建、编辑订阅时选季和每季的集数范围
// 季列表来自 /catalog/tv/{id} 的 seasons；一季都不选就是全部季（以后的新季也算）。
// 选中的季可以设最小集、最大集、排除集；三项都合法才发出去，填错就地提示。
import { computed, reactive, watch } from 'vue'
import type { CatalogSeasonSummary } from '@/types/media'
import {
  formatEpisodeList,
  type EpisodeRange,
  parseEpisodeList,
  setEpisodeRange,
  toggleSeason,
  type Selection,
} from '../selection'

const props = withDefaults(
  defineProps<{
    seasons: CatalogSeasonSummary[]
    modelValue: Selection
    disabled?: boolean
  }>(),
  { disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [selection: Selection] }>()

interface RowDraft {
  min: string
  max: string
  exclude: string
  error: string
}

const drafts = reactive<Record<number, RowDraft>>({})

const known = computed(() =>
  props.seasons
    .filter((s): s is CatalogSeasonSummary & { season_number: number } =>
      Number.isInteger(s.season_number),
    )
    .sort((a, b) => a.season_number - b.season_number),
)
const selected = computed(() =>
  props.modelValue.mode === 'explicit' ? props.modelValue.seasons : [],
)

function seasonName(season: { season_number: number; name?: string | null }): string {
  if (season.name?.trim()) return season.name.trim()
  return season.season_number === 0 ? '特别篇' : `第 ${season.season_number} 季`
}

function fromRange(range: EpisodeRange | undefined): RowDraft {
  return {
    min: range?.min_episode != null ? String(range.min_episode) : '',
    max: range?.max_episode != null ? String(range.max_episode) : '',
    exclude: range ? formatEpisodeList(range.exclude_episodes) : '',
    error: '',
  }
}

/** 输入框里的内容解析出来和这个范围一样（自己刚发出去的值回来了） */
function matches(draft: RowDraft, range: EpisodeRange | undefined): boolean {
  const exclude = parseEpisodeList(draft.exclude)
  const wanted = range?.exclude_episodes ?? []
  return (
    readNumber(draft.min) === (range?.min_episode ?? null) &&
    readNumber(draft.max) === (range?.max_episode ?? null) &&
    exclude !== 'invalid' &&
    exclude.length === wanted.length &&
    exclude.every((n, i) => n === wanted[i])
  )
}

// 每个选中的季一行输入。外面换了值（换了订阅、重置表单）就按新值重填；自己发出去的值回来、
// 或者这一行正填错着，就不动用户手里的输入。
watch(
  () => [selected.value, props.modelValue.episode_ranges] as const,
  () => {
    for (const season of selected.value) {
      const range = props.modelValue.episode_ranges?.[String(season)]
      const draft = drafts[season]
      if (!draft || (!draft.error && !matches(draft, range))) drafts[season] = fromRange(range)
    }
    for (const key of Object.keys(drafts)) {
      if (!selected.value.includes(Number(key))) delete drafts[Number(key)]
    }
  },
  { immediate: true, deep: true },
)

function toggle(season: number): void {
  if (props.disabled) return
  emit('update:modelValue', toggleSeason(props.modelValue, season))
}

function readNumber(text: string): number | null | 'invalid' {
  const value = text.trim()
  if (!value) return null
  return /^\d+$/.test(value) && Number(value) >= 1 ? Number(value) : 'invalid'
}

function onInput(season: number, field: 'min' | 'max' | 'exclude', event: Event): void {
  const draft = drafts[season]
  draft[field] = (event.target as HTMLInputElement).value
  const min = readNumber(draft.min)
  const max = readNumber(draft.max)
  const exclude = parseEpisodeList(draft.exclude)
  if (min === 'invalid' || max === 'invalid') {
    draft.error = '最小集、最大集要填正整数，不限就留空'
    return
  }
  if (min !== null && max !== null && max < min) {
    draft.error = '最大集不能小于最小集'
    return
  }
  if (exclude === 'invalid') {
    draft.error = '排除集写集号，用逗号分开，例如 5, 7, 9-10'
    return
  }
  draft.error = ''
  emit(
    'update:modelValue',
    setEpisodeRange(props.modelValue, season, {
      min_episode: min,
      max_episode: max,
      exclude_episodes: exclude,
    }),
  )
}
</script>

<template>
  <div class="sep">
    <div v-if="known.length > 0" class="sep-chips" role="group" aria-label="选季">
      <button
        v-for="season in known"
        :key="season.season_number"
        type="button"
        class="sep-chip"
        :class="{ 'is-on': selected.includes(season.season_number) }"
        :aria-pressed="selected.includes(season.season_number)"
        :data-season="season.season_number"
        :disabled="disabled"
        @click="toggle(season.season_number)"
      >
        {{ seasonName(season) }}
        <span v-if="season.episode_count != null" class="m-num sep-count"
          >{{ season.episode_count }} 集</span
        >
      </button>
    </div>
    <p v-if="selected.length === 0" class="sep-note" data-test="all-seasons">
      没选季：订全部季，以后出的新季也会订上{{ known.length === 0 ? '（没读到季列表）' : '' }}。
    </p>

    <ul v-else class="sep-ranges">
      <li v-for="season in selected" :key="season" class="sep-range" :data-range="season">
        <span class="sep-range-name">{{
          seasonName(known.find((s) => s.season_number === season) ?? { season_number: season })
        }}</span>
        <label>
          从第
          <input
            class="m-input sep-num m-num"
            inputmode="numeric"
            data-field="min"
            :value="drafts[season].min"
            :disabled="disabled"
            placeholder="1"
            :aria-label="`第 ${season} 季最小集`"
            @input="onInput(season, 'min', $event)"
          />
          集
        </label>
        <label>
          到第
          <input
            class="m-input sep-num m-num"
            inputmode="numeric"
            data-field="max"
            :value="drafts[season].max"
            :disabled="disabled"
            placeholder="最后"
            :aria-label="`第 ${season} 季最大集`"
            @input="onInput(season, 'max', $event)"
          />
          集
        </label>
        <label class="sep-exclude">
          排除
          <input
            class="m-input m-num"
            data-field="exclude"
            :value="drafts[season].exclude"
            :disabled="disabled"
            placeholder="例如 5, 7, 9-10"
            :aria-label="`第 ${season} 季排除的集`"
            @input="onInput(season, 'exclude', $event)"
          />
        </label>
        <p v-if="drafts[season].error" class="sep-error" role="alert">
          {{ drafts[season].error }}
        </p>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.sep {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sep-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.sep-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  color: var(--m-text-2);
  font: inherit;
  font-size: var(--fs-sm);
  cursor: pointer;
}
.sep-chip.is-on {
  color: var(--m-text);
  border-color: color-mix(in srgb, var(--accent) 60%, transparent);
  background: color-mix(in srgb, var(--accent) 16%, transparent);
}
.sep-count {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sep-note {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.sep-ranges {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sep-range {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 14px;
  padding: 8px 12px;
  border-radius: var(--radius-sm, 8px);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sep-range label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.sep-range-name {
  min-width: 64px;
  color: var(--m-text);
  font-weight: 600;
}
.sep-num {
  width: 64px;
}
.sep-exclude input {
  width: 160px;
}
.sep-error {
  width: 100%;
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
</style>
