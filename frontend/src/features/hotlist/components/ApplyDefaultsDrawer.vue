<script setup lang="ts">
// features/hotlist/components/ApplyDefaultsDrawer.vue —— 把已保存的默认规则应用到已有订阅
// 后端没有批量接口：先逐个列出会改什么，勾选后由 run（store.applyRulesTo）逐个写回。
// 只覆盖表单管的字段（MANAGED_RULE_KEYS）；Telegram 里设的类型标签等原样保留，列在每一项下面。
import { computed, ref, useId, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import Icon from '@/components/Icon.vue'
import RuleTags from './RuleTags.vue'
import type { AutoRules, Subscription } from '../api'
import { chatLabel, keptRuleTags, ruleDiff, type RuleDiffRow, type RuleTag } from '../hotlistView'

type RunResult = { applied: number; failed: Array<{ sub: Subscription; detail: string }> }

const props = withDefaults(
  defineProps<{
    open: boolean
    subs: Subscription[]
    /** 已保存的默认规则（不是编辑中的草稿） */
    defaults: AutoRules
    titleOf: (sub: Subscription) => string
    run: (targets: Subscription[], onProgress: (done: number, total: number) => void) => Promise<RunResult>
    prefChatId?: number | string | null
  }>(),
  { prefChatId: null },
)
const emit = defineEmits<{ close: []; done: [result: { applied: number; failed: number }] }>()

interface Row {
  key: string
  sub: Subscription
  title: string
  chat: { text: string; title: string }
  diff: RuleDiffRow[]
  kept: RuleTag[]
}

const uid = useId()
const keyOf = (sub: Subscription) => `${sub.chat_id}::${sub.list_key}`

const rows = computed<Row[]>(() =>
  props.subs.map((sub) => ({
    key: keyOf(sub),
    sub,
    title: props.titleOf(sub),
    chat: chatLabel(sub.chat_id, props.prefChatId),
    diff: ruleDiff(sub, props.defaults),
    kept: keptRuleTags(sub),
  })),
)
const changed = computed(() => rows.value.filter((r) => r.diff.length))
const same = computed(() => rows.value.filter((r) => !r.diff.length))

const selected = ref(new Set<string>())
const applying = ref(false)
const progress = ref({ done: 0, total: 0 })
const failures = ref<Array<{ key: string; title: string; detail: string }>>([])

watch(
  () => props.open,
  (open) => {
    if (!open) return
    selected.value = new Set(changed.value.map((r) => r.key))
    failures.value = []
  },
  { immediate: true },
)

const targets = computed(() => changed.value.filter((r) => selected.value.has(r.key)))
const allChecked = computed(() => changed.value.length > 0 && targets.value.length === changed.value.length)
const someChecked = computed(() => targets.value.length > 0 && !allChecked.value)

function toggle(key: string, on: boolean): void {
  const next = new Set(selected.value)
  if (on) next.add(key)
  else next.delete(key)
  selected.value = next
}
function toggleAll(on: boolean): void {
  selected.value = new Set(on ? changed.value.map((r) => r.key) : [])
}

const applyLabel = computed(() =>
  applying.value ? `应用中 ${progress.value.done}/${progress.value.total}…` : `应用到 ${targets.value.length} 个订阅`,
)

async function onApply(): Promise<void> {
  if (applying.value || !targets.value.length) return
  const picked = targets.value.map((r) => r.sub)
  const titles = new Map(targets.value.map((r) => [r.key, r.title]))
  applying.value = true
  failures.value = []
  progress.value = { done: 0, total: picked.length }
  try {
    const r = await props.run(picked, (done, total) => {
      progress.value = { done, total }
    })
    failures.value = r.failed.map((f) => ({ key: keyOf(f.sub), title: titles.get(keyOf(f.sub)) ?? props.titleOf(f.sub), detail: f.detail }))
    // 写好的不再勾选；失败的留着，可以直接重试
    selected.value = new Set(failures.value.map((f) => f.key))
    emit('done', { applied: r.applied, failed: r.failed.length })
  } finally {
    applying.value = false
  }
}
</script>

<template>
  <Drawer :open="open" width="600px" mobile="fullscreen" :dismissible="!applying" :lock-scroll="false" @close="emit('close')">
    <template #hero="{ titleId }">
      <div class="ad-hero">
        <span class="ad-icon" aria-hidden="true"><Icon name="sliders" :size="18" /></span>
        <div class="ad-hero-text">
          <p class="ad-eyebrow">默认规则</p>
          <h2 :id="titleId">应用到已有订阅</h2>
          <p class="ad-meta">只改评分、名次、类型、年份、标题关键词和「详情缺失时」这几项，其余规则原样保留。</p>
        </div>
      </div>
    </template>

    <div v-if="failures.length" class="ad-failed" role="alert">
      <p class="ad-failed-title">{{ failures.length }} 个订阅没有写入</p>
      <ul>
        <li v-for="f in failures" :key="f.key">
          <b>{{ f.title }}</b>：{{ f.detail }}
        </li>
      </ul>
      <p class="ad-failed-hint">还在列表里的仍然勾选着，可以直接再试一次。</p>
    </div>

    <div v-if="!subs.length" class="ad-empty">
      <Icon name="list" :size="20" />
      <p>还没有订阅。新建的订阅会自动复制一份默认规则。</p>
    </div>
    <div v-else-if="!changed.length" class="ad-empty">
      <Icon name="check" :size="20" />
      <p>现有订阅都已和默认规则一致，没有要改的。</p>
    </div>
    <template v-else>
      <p class="ad-lede">
        改规则只影响之后检查时还没建订阅的条目：订阅后新上榜的会按新规则重新判断；订阅时就在榜上的、补抓处理过的、暂停期间上榜的不会再自动判断，要按新规则处理就手动补抓。已经建好的订阅不受影响。
      </p>

      <div class="ad-list-head">
        <label class="ad-check-all">
          <input
            type="checkbox"
            data-select-all
            :checked="allChecked"
            :indeterminate="someChecked"
            :disabled="applying"
            @change="toggleAll(($event.target as HTMLInputElement).checked)"
          />
          <span>全选</span>
        </label>
        <span class="ad-count">与默认规则不同 <b class="m-num">{{ changed.length }}</b> 个</span>
      </div>

      <ul class="ad-list">
        <li v-for="(row, i) in changed" :key="row.key" class="ad-item" :class="{ 'is-off': !selected.has(row.key) }" :data-key="row.sub.list_key">
          <label class="ad-item-head">
            <input
              type="checkbox"
              :checked="selected.has(row.key)"
              :disabled="applying"
              :aria-describedby="`${uid}-d${i}`"
              @change="toggle(row.key, ($event.target as HTMLInputElement).checked)"
            />
            <span class="ad-title">{{ row.title }}</span>
            <span class="ad-chat" :title="row.chat.title">{{ row.chat.text }}</span>
          </label>
          <dl :id="`${uid}-d${i}`" class="ad-diff">
            <div v-for="d in row.diff" :key="d.label" class="ad-diff-row">
              <dt>{{ d.label }}</dt>
              <dd>
                <s class="ad-from">{{ d.from }}</s>
                <span class="ad-arrow" aria-hidden="true">→</span>
                <span class="sr-only">改为</span>
                <b class="ad-to">{{ d.to }}</b>
              </dd>
            </div>
          </dl>
          <div v-if="row.kept.length" class="ad-kept">
            <span class="ad-kept-label">保留</span>
            <RuleTags :tags="row.kept" />
          </div>
        </li>
      </ul>
    </template>

    <details v-if="same.length" class="ad-same">
      <summary>已一致的订阅（{{ same.length }}）</summary>
      <ul>
        <li v-for="row in same" :key="row.key">
          {{ row.title }}<span class="ad-chat" :title="row.chat.title">{{ row.chat.text }}</span>
        </li>
      </ul>
    </details>

    <template #footer>
      <div class="ad-foot">
        <span class="ad-spacer" />
        <button type="button" class="m-btn m-btn-ghost" :disabled="applying" @click="emit('close')">取消</button>
        <button type="button" class="m-btn m-btn-primary" :disabled="applying || !targets.length" @click="onApply">{{ applyLabel }}</button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
.ad-hero {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 22px 56px 18px 22px;
}
.ad-icon {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  box-shadow: 0 0 18px -6px var(--accent);
}
.ad-hero-text {
  min-width: 0;
}
.ad-eyebrow {
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--m-text-3);
}
.ad-hero h2 {
  margin-top: 2px;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--m-text);
}
.ad-meta {
  margin-top: 4px;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--m-text-2);
}
.ad-lede {
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--m-text-2);
}
.ad-failed {
  margin-bottom: 16px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--state-error) 40%, transparent);
  background: color-mix(in srgb, var(--state-error) 9%, transparent);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ad-failed-title {
  font-weight: 600;
  color: var(--state-error);
}
.ad-failed ul {
  margin-top: 6px;
  padding-left: 18px;
  list-style: disc;
  line-height: 1.6;
}
.ad-failed b {
  color: var(--m-text);
  font-weight: 600;
}
.ad-failed-hint {
  margin-top: 6px;
  color: var(--m-text-3);
}
.ad-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 48px 12px;
  text-align: center;
  font-size: var(--fs-base);
  color: var(--m-text-2);
}
.ad-empty svg {
  color: var(--m-text-3);
}
.ad-list-head {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 18px;
  padding: 0 4px 10px;
  border-bottom: 1px solid var(--m-line);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ad-check-all {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}
.ad-count {
  margin-left: auto;
  color: var(--m-text-3);
}
.ad-count b {
  margin: 0 2px;
  color: var(--m-text);
}
input[type='checkbox'] {
  width: 16px;
  height: 16px;
  margin: 0;
  flex-shrink: 0;
  accent-color: var(--accent);
  cursor: pointer;
}
input[type='checkbox']:disabled {
  cursor: not-allowed;
}
.ad-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
  list-style: none;
}
.ad-item {
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  transition:
    opacity var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing);
}
.ad-item:hover {
  border-color: var(--m-line-2);
}
.ad-item.is-off {
  opacity: 0.55;
}
.ad-item-head {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  cursor: pointer;
}
.ad-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.ad-chat {
  flex-shrink: 0;
  margin-left: auto;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ad-diff {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 5px 14px;
  margin: 10px 0 0 26px;
  font-size: var(--fs-sm);
}
.ad-diff-row {
  display: contents;
}
.ad-diff dt {
  color: var(--m-text-3);
}
.ad-diff dd {
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--m-text-2);
}
.ad-from {
  color: var(--m-text-3);
  text-decoration-color: color-mix(in srgb, var(--m-text-3) 60%, transparent);
}
.ad-arrow {
  margin: 0 6px;
  color: var(--m-text-3);
}
.ad-to {
  font-weight: 600;
  color: var(--accent-text);
}
.ad-kept {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin: 10px 0 0 26px;
}
.ad-kept-label {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ad-same {
  margin-top: 18px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ad-same summary {
  width: fit-content;
  padding: 4px 0;
  cursor: pointer;
}
.ad-same summary:hover {
  color: var(--m-text-2);
}
.ad-same ul {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
  padding-left: 4px;
  list-style: none;
  color: var(--m-text-2);
}
.ad-same .ad-chat {
  margin-left: 8px;
}
.ad-foot {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
}
.ad-spacer {
  flex: 1;
}
@media (max-width: 768px) {
  .ad-diff,
  .ad-kept {
    margin-left: 0;
  }
}
</style>
