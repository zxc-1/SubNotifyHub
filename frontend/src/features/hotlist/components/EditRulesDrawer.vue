<script setup lang="ts">
// features/hotlist/components/EditRulesDrawer.vue —— 编辑一个订阅的规则
// 表单管的字段（MANAGED_RULE_KEYS）可改；Telegram 里设的类型标签、旧的地区标记原样保留，列在底部。
// 暂停状态由货架上的「暂停 / 恢复」管，这里只在顶部提示：暂停期间规则不用于自动建订阅。
// 保存发 rulesPatch：top_n 与 auto_top_n 同步，改回「全部」时发 null 删掉旧 top_n。
import { computed, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import Icon from '@/components/Icon.vue'
import RuleFields from './RuleFields.vue'
import RuleTags from './RuleTags.vue'
import type { AutoRules, Subscription, SubscriptionPrecondition } from '../api'
import { chatLabel, isPaused, keptRuleTags, listKind, MANAGED_RULE_KEYS, rulesPatch, ruleValidationErrors, subscriptionPrecondition, type RuleTag } from '../hotlistView'
import { countRulesDiff } from '../utils'

const props = withDefaults(
  defineProps<{
    open: boolean
    sub: Subscription | null
    title: string
    prefChatId?: number | string | null
    saving?: boolean
    saveError?: string
    conflict?: boolean
    deleted?: boolean
    reloadKey?: number
  }>(),
  { prefChatId: null, saving: false, saveError: '', conflict: false, deleted: false, reloadKey: 0 },
)
const emit = defineEmits<{ close: []; reload: []; save: [patch: { auto_rules: AutoRules; top_n: number | null }, expected?: SubscriptionPrecondition] }>()

// 表单只装表单管的字段；前 N 名仅在没有 auto_top_n 时读取旧 top_n，显式 null 表示不限。
function managedOf(sub: Subscription | null): AutoRules {
  const rules = (sub?.filters?.auto_rules ?? {}) as Record<string, unknown>
  const out: Record<string, unknown> = {}
  for (const k of MANAGED_RULE_KEYS) if (rules[k] != null) out[k] = rules[k]
  const legacyTopN = Number(sub?.filters?.top_n)
  if (!Object.prototype.hasOwnProperty.call(rules, 'auto_top_n') && legacyTopN > 0) out.auto_top_n = legacyTopN
  return out as AutoRules
}

const initial = ref<AutoRules>({})
const form = ref<AutoRules>({})
const base = ref<Subscription | null>(null)
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const identity = (sub: Subscription | null) => sub ? `${sub.chat_id}::${sub.list_key}` : ''
const dirty = computed(() => countRulesDiff(initial.value, form.value) > 0)
const invalid = computed(() => ruleValidationErrors(rulesPatch(base.value?.filters?.auto_rules, form.value).auto_rules))
function reset(): void {
  base.value = clone(props.sub)
  initial.value = managedOf(base.value)
  form.value = clone(initial.value)
}
// 每次打开都从订阅当前的规则重来，关掉抽屉不留半截改动
watch(
  () => [props.open, props.sub, props.reloadKey] as const,
  ([open, sub, reloadKey], previous) => {
    if (open && (!previous?.[0] || identity(sub) !== identity(base.value) || reloadKey !== previous?.[2] || !dirty.value)) reset()
  },
  { immediate: true },
)

const kind = computed(() => listKind(props.sub?.list_key ?? ''))
const chat = computed(() => (props.sub ? chatLabel(props.sub.chat_id, props.prefChatId) : null))
const pageSize = computed(() => Number(props.sub?.filters?.page_size) || null)
const paused = computed(() => (props.sub ? isPaused(props.sub) : false))
const hasRegion = computed(() => !!base.value?.filters?.auto_rules?.region)
// 说明放在下方一句话里，chip 本身不带 title，读屏不重复念
const kept = computed<RuleTag[]>(() => (base.value ? keptRuleTags(base.value) : []))

function setField(field: keyof AutoRules, value: AutoRules[keyof AutoRules] | undefined): void {
  const next = { ...form.value } as Record<string, unknown>
  if (value === undefined) delete next[field]
  else next[field] = value
  form.value = next as AutoRules
}

function onSave(): void {
  if (!base.value || !dirty.value || props.saving || props.conflict || props.deleted || invalid.value.length) return
  emit('save', rulesPatch(base.value.filters?.auto_rules, form.value), subscriptionPrecondition(base.value))
}
</script>

<template>
  <Drawer :open="open" width="560px" mobile="fullscreen" :dismissible="!saving" :lock-scroll="false" @close="emit('close')">
    <template #hero="{ titleId }">
      <div class="er-hero">
        <span class="er-kind" aria-hidden="true"><Icon :name="kind.icon" :size="18" /></span>
        <div class="er-hero-text">
          <p class="er-eyebrow">编辑规则</p>
          <h2 :id="titleId">{{ title }}</h2>
          <p class="er-meta">
            {{ kind.label }}<template v-if="chat"> · <span :title="chat.title">{{ chat.text }}</span></template>
          </p>
        </div>
      </div>
    </template>

    <p v-if="paused" class="er-paused" role="note">
      <Icon name="pause" :size="14" />
      <span>这个订阅已暂停：规则保存后，恢复后的轮询才会按它自动建订阅；手动补抓现在就按这里的规则走。</span>
    </p>

    <div v-if="saveError" class="er-paused" role="alert">
      <p>{{ saveError }}</p>
      <button v-if="conflict" type="button" class="m-btn m-btn-ghost m-btn-sm" data-action="reload-rules" :disabled="saving" @click="emit('reload')">重新加载规则…</button>
    </div>

    <p v-if="invalid.length" class="er-paused" role="alert">{{ invalid.join('；') }}。请修正后再保存；类型标签需在 Telegram 中修正。</p>

    <RuleFields :rules="form" id-prefix="edit" variant="plain" :page-size="pageSize" @set="setField" />

    <div v-if="kept.length" class="er-kept">
      <h3>这里改不了的规则</h3>
      <p>在 Telegram 里设置或旧版本留下，保存时原样保留。</p>
      <RuleTags :tags="kept" />
      <p v-if="hasRegion" class="er-note">标「不生效」的旧地区标记仅展示，不参与筛选。</p>
    </div>

    <template #footer>
      <div class="er-foot">
        <span v-show="dirty" class="er-dirty">有未保存的改动</span>
        <span class="er-spacer" />
        <button type="button" class="m-btn m-btn-ghost" :disabled="saving" @click="emit('close')">取消</button>
        <button type="button" class="m-btn m-btn-primary" :disabled="!dirty || saving || conflict || deleted || !!invalid.length" @click="onSave">{{ saving ? '保存中…' : '保存' }}</button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
.er-hero {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 22px 56px 18px 22px;
}
.er-kind {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  color: var(--accent-2);
  background: color-mix(in srgb, var(--accent-2) 12%, transparent);
  box-shadow: 0 0 18px -6px var(--accent-2);
}
.er-hero-text {
  min-width: 0;
}
.er-eyebrow {
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--m-text-3);
}
.er-hero h2 {
  margin-top: 2px;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.er-meta {
  margin-top: 4px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.er-paused {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 16px;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  background: color-mix(in srgb, var(--state-warning) 11%, transparent);
}
.er-paused > svg {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--state-warning);
}
.er-kept {
  margin-top: 22px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  border: 1px dashed var(--m-line-2);
  background: var(--m-fill-1);
}
.er-kept h3 {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.er-kept > p {
  margin-top: 3px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.er-kept :deep(.hl-rule-tags) {
  margin-top: 10px;
}
.er-kept > .er-note {
  margin-top: 10px;
  line-height: 1.55;
}
.er-foot {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
}
.er-spacer {
  flex: 1;
}
.er-dirty {
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
</style>
