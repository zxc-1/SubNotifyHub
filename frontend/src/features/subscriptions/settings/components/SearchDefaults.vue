<script lang="ts">
import type { SettingsDraft } from '../settingsDraft'

/** 订阅设置「搜索」一块管的字段 */
export type SearchPart = Pick<
  SettingsDraft,
  'search_sources' | 'search_keywords' | 'validation' | 'enable_rapid' | 'source_providers'
>
</script>

<script setup lang="ts">
// features/subscriptions/settings/components/SearchDefaults.vue —— 订阅设置的「搜索」一块（设计 6.2「设置」）
// 来源三种：按全局（null，全局开着的都用）、自定义（排好顺序、开着的才用）、不搜索（空表，只用自选链接）。
// 自定义时排序和开关记在这里：草稿里只存开着的来源 ID，关着的那几项的位置靠这张表留着；
// 一个都没开时还停在「自定义」并写明等于不搜索，免得选项自己跳走。外面的值变了（撤销、恢复默认、重新读取）才重排。
// 验链三项空着按全局 search.validation，占位写出全局的值。
// 收哪些网盘的分享（source_providers）只在开了秒传时有用（后端 search/policy.py 的 effective_providers）：
// null 是能秒传的都收；一个都不选后端当成全部，所以最后一个开着的不能关。
import { computed, ref, watch } from 'vue'
import { providerLabel } from '@/api/media/directories'
import OptionalNumber from '@/features/media/components/OptionalNumber.vue'
import OrderedToggleList, {
  type ToggleItem,
} from '@/features/media/components/OrderedToggleList.vue'
import type { SearchSourceWarning, ValidationBudget } from '@/types/media'
import KeywordsInput from '../../components/KeywordsInput.vue'
import { sourceItems, type SourceOption } from '../../subscriptionForm'
import { sourceWarningText } from '../../subscriptionView'
import { MAX_SEARCH_KEYWORDS, type SourceId } from '../settingsDraft'

type SourcesMode = 'global' | 'custom' | 'off'

const props = withDefaults(
  defineProps<{
    modelValue: SearchPart
    sources: SourceOption[]
    /** 能力表的 source_providers：目标网盘加上能秒传过去的网盘 */
    providers: string[]
    globalValidation: ValidationBudget | null
    warnings?: SearchSourceWarning[]
    disabled?: boolean
  }>(),
  { warnings: () => [], disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [value: SearchPart] }>()

function update(patch: Partial<SearchPart>): void {
  emit('update:modelValue', { ...props.modelValue, ...patch })
}

// ---- 来源 ----
const modeOf = (value: SourceId[] | null): SourcesMode =>
  value === null ? 'global' : value.length === 0 ? 'off' : 'custom'
const MODES: Array<{ value: SourcesMode; label: string }> = [
  { value: 'global', label: '按全局' },
  { value: 'custom', label: '自定义' },
  { value: 'off', label: '不搜索' },
]

const mode = ref<SourcesMode>(modeOf(props.modelValue.search_sources))
const items = ref<ToggleItem[]>(sourceItems(props.modelValue.search_sources, props.sources))
/** 自己发出去的来源（JSON）；回到 props 时不重排 */
let emitted: string | null = null

watch(
  () => JSON.stringify(props.modelValue.search_sources),
  (next) => {
    if (next === emitted) return
    emitted = null
    mode.value = modeOf(props.modelValue.search_sources)
    items.value = sourceItems(props.modelValue.search_sources, props.sources)
  },
)
watch(
  () => props.sources,
  (next) => (items.value = sourceItems(props.modelValue.search_sources, next)),
)

function sendSources(value: SourceId[] | null): void {
  emitted = JSON.stringify(value)
  update({ search_sources: value })
}

const enabledIds = (list: ToggleItem[]) =>
  list.filter((item) => item.enabled).map((item) => item.id as SourceId)

function setMode(next: SourcesMode): void {
  if (next === mode.value) return
  mode.value = next
  if (next === 'custom') {
    items.value = sourceItems(null, props.sources)
    sendSources(enabledIds(items.value))
  } else {
    sendSources(next === 'global' ? null : [])
  }
}

function onItems(next: ToggleItem[]): void {
  items.value = next
  sendSources(enabledIds(next))
}

const noneEnabled = computed(() => mode.value === 'custom' && !items.value.some((i) => i.enabled))

// ---- 验链 ----
type BudgetKey = keyof SearchPart['validation']
const BUDGET: Array<{ key: BudgetKey; before: string; after: string; decimal: boolean }> = [
  { key: 'max_attempted', before: '最多尝试', after: '个链接', decimal: false },
  { key: 'max_valid_discovered', before: '找到', after: '个有效就停', decimal: false },
  { key: 'interval_seconds', before: '每个间隔', after: '秒', decimal: true },
]

function placeholder(key: BudgetKey): string {
  const value = props.globalValidation?.[key]
  return value === undefined || value === null ? '按全局' : `按全局（${value}）`
}

function setBudget(key: BudgetKey, value: number | null): void {
  update({ validation: { ...props.modelValue.validation, [key]: value } })
}

// ---- 秒传和收哪些网盘 ----
const providerList = computed(() => {
  const listed = props.modelValue.source_providers ?? []
  return [...props.providers, ...listed.filter((p) => !props.providers.includes(p))]
})
const providerOn = (provider: string) =>
  props.modelValue.source_providers === null || props.modelValue.source_providers.includes(provider)
const onCount = computed(() => providerList.value.filter(providerOn).length)

function toggleProvider(provider: string): void {
  const current = props.modelValue.source_providers ?? [...providerList.value]
  const next = current.includes(provider)
    ? current.filter((p) => p !== provider)
    : [...current, provider]
  if (next.length > 0) update({ source_providers: next })
}
</script>

<template>
  <div class="sd">
    <div class="ss-row">
      <span class="ss-label">来源</span>
      <div class="ss-control">
        <div class="m-seg is-sm" role="radiogroup" aria-label="新订阅默认用哪些来源">
          <button
            v-for="m in MODES"
            :key="m.value"
            type="button"
            role="radio"
            :class="{ 'is-active': mode === m.value }"
            :aria-checked="mode === m.value"
            :data-sources="m.value"
            :disabled="disabled"
            @click="setMode(m.value)"
          >
            {{ m.label }}
          </button>
        </div>
        <p v-if="mode === 'global'" class="ss-note">
          全局开着的来源都用，顺序照集成总线「资源搜索」里的。
        </p>
        <template v-else-if="mode === 'custom'">
          <OrderedToggleList
            :model-value="items"
            label="新订阅默认的来源顺序"
            :disabled="disabled"
            @update:model-value="onItems"
          />
          <p v-if="noneEnabled" class="ss-note is-warn" data-test="sources-empty">
            一个来源都没开，等于「不搜索」。
          </p>
        </template>
        <p v-else class="ss-note" data-test="no-search">
          新订阅默认不自动搜索，只用订阅自己的自选链接。
        </p>
        <p class="ss-note">全局停用的来源在这里打开也不会用；有自选链接时总是先用自选链接。</p>
        <ul v-if="warnings.length > 0" class="sd-warnings" data-test="save-warnings" role="status">
          <li v-for="(w, i) in warnings" :key="`${w.source}:${w.code}:${i}`">
            {{ sourceWarningText(w) }}
          </li>
        </ul>
      </div>
    </div>

    <div class="ss-row">
      <span class="ss-label">再搜这些词</span>
      <div class="ss-control">
        <KeywordsInput
          data-field="keywords"
          :model-value="modelValue.search_keywords"
          label="新订阅默认再搜的词"
          placeholder="用逗号分开，例如 英文名, 别名"
          :disabled="disabled"
          @update:model-value="update({ search_keywords: $event })"
        />
        <p class="ss-note">除了片名以外再搜的词，最多 {{ MAX_SEARCH_KEYWORDS }} 个。</p>
      </div>
    </div>

    <div class="ss-row">
      <span class="ss-label">验链</span>
      <div class="ss-control">
        <div class="ss-inline">
          <label v-for="b in BUDGET" :key="b.key" class="ss-num">
            {{ b.before }}
            <OptionalNumber
              :data-field="b.key"
              :model-value="modelValue.validation[b.key]"
              :inputmode="b.decimal ? 'decimal' : 'numeric'"
              :placeholder="placeholder(b.key)"
              :disabled="disabled"
              @update:model-value="setBudget(b.key, $event)"
            />
            {{ b.after }}
          </label>
        </div>
        <p class="ss-note">每轮找到资源后先核验链接；空着按全局的设置，间隔可以填 0.5 秒。</p>
      </div>
    </div>

    <div class="ss-row">
      <span class="ss-label">秒传</span>
      <div class="ss-control">
        <label class="ss-switch">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            data-field="enable_rapid"
            :checked="modelValue.enable_rapid"
            :disabled="disabled"
            @change="update({ enable_rapid: ($event.target as HTMLInputElement).checked })"
          />
          别的网盘的分享也收，先试秒传到目标网盘
        </label>
        <template v-if="modelValue.enable_rapid && providerList.length > 0">
          <div class="sd-providers" role="group" aria-label="收哪些网盘的分享">
            <button
              v-for="p in providerList"
              :key="p"
              type="button"
              class="sd-chip"
              :class="{ 'is-on': providerOn(p) }"
              :aria-pressed="providerOn(p)"
              :data-provider="p"
              :disabled="disabled || (providerOn(p) && onCount === 1)"
              @click="toggleProvider(p)"
            >
              {{ providerLabel(p) }}
            </button>
            <button
              v-if="modelValue.source_providers !== null"
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-test="providers-all"
              :disabled="disabled"
              @click="update({ source_providers: null })"
            >
              全部
            </button>
          </div>
          <p class="ss-note">
            {{
              modelValue.source_providers === null
                ? '能秒传的网盘都收。'
                : '只收选中网盘的分享；至少留一个。'
            }}
          </p>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sd {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.sd-warnings {
  margin: 0;
  padding: 8px 12px 8px 28px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
}
.sd-providers {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.sd-chip {
  height: 26px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  color: var(--m-text-3);
  font: inherit;
  font-size: var(--fs-xs);
  cursor: pointer;
}
.sd-chip.is-on {
  color: var(--m-text);
  border-color: color-mix(in srgb, var(--accent) 50%, var(--m-line));
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.sd-chip:disabled {
  cursor: default;
}
</style>
