<script setup lang="ts">
// features/hotlist/DefaultsPage.vue —— 热榜订阅 · 新订阅默认规则
// 骨架：模块 tab（兼标题）→ 页首说明作用范围 → 左：三组规则全部展开（RuleFields 卡片版）/ 右：粘性规则预览 +「应用到已有订阅…」→ 未保存浮条。
// 默认规则只在网页新建订阅时复制一份（订阅榜单 / 链接订阅）；已有订阅要同步，走「应用到已有订阅…」逐个预览后写回（方案 §4.4、§8.1）。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import HotlistChrome from './components/HotlistChrome.vue'
import RuleFields from './components/RuleFields.vue'
import RuleTags from './components/RuleTags.vue'
import ApplyDefaultsDrawer from './components/ApplyDefaultsDrawer.vue'
import { useHotlistStore } from './store'
import type { AutoRules, Subscription } from './api'
import { getListTitle } from './utils'
import { ruleDiff, ruleTags, ruleValidationErrors, scanWindow } from './hotlistView'

const store = useHotlistStore()
const toast = useToast()
const { dirty, dirtyDiffCount, dirtyActive, subs } = storeToRefs(store)

function onSet(field: keyof AutoRules, value: AutoRules[keyof AutoRules] | undefined): void {
  store.setDirtyField(field, value)
}

// 预览跟着草稿走；有未保存改动时标出来
const previewTags = computed(() => ruleTags(dirty.value.current))
const previewScan = computed(() => scanWindow(dirty.value.current))

const saving = ref(false)
const invalid = computed(() => ruleValidationErrors(dirty.value.current))
async function onSave(): Promise<void> {
  if (saving.value || !dirtyActive.value || invalid.value.length) return
  saving.value = true
  try {
    const r = await store.saveDirty()
    if (r.ok) toast.success('默认规则已保存')
    else toast.error(`保存失败：${r.detail ?? ''}`)
  } finally {
    saving.value = false
  }
}
function onDiscard(): void {
  store.discardDirty()
  toast.info('已放弃未保存的变更')
}

// ----- 应用到已有订阅：用已保存的默认规则，不用草稿 -----
const titleOf = (s: Subscription) => getListTitle(s.list_key, store.snapshotFor(s.list_key), store.builtins)
const differing = computed(() => subs.value.filter((s) => ruleDiff(s, store.defaultRules).length).length)
const applyHint = computed(() => {
  if (dirtyActive.value) return '先保存上面的改动，再应用到已有订阅。'
  if (!subs.value.length) return '还没有订阅。新建的订阅会自动复制一份默认规则。'
  if (!differing.value) return `现有订阅都和默认规则一致（共 ${subs.value.length} 个）。`
  return `${differing.value} 个订阅与默认规则不同（共 ${subs.value.length} 个），逐个看过改动再勾选写回。`
})
const applyOpen = ref(false)
const applySubs = ref<Subscription[]>([])
const applyDefaults = ref<AutoRules>({})
function openApply(): void {
  applySubs.value = JSON.parse(JSON.stringify(subs.value)) as Subscription[]
  applyDefaults.value = JSON.parse(JSON.stringify(store.defaultRules)) as AutoRules
  applyOpen.value = true
}
const runApply = (targets: Subscription[], onProgress: (done: number, total: number) => void) => store.applyRulesTo(targets, applyDefaults.value, onProgress)
function onApplyDone(r: { applied: number; failed: number }): void {
  if (!r.failed) {
    toast.success(`已应用到 ${r.applied} 个订阅`)
    applyOpen.value = false
    return
  }
  // 失败的留在抽屉里、保持勾选，可以直接重试
  toast.warn(`已应用到 ${r.applied} 个订阅，${r.failed} 个没有写入，原因见抽屉里的列表`)
}

watch(
  () => store.degradedDetail,
  (v) => {
    if (v) toast.warn(v)
  },
)
onMounted(() => {
  void store.loadList()
})
onBeforeUnmount(() => {
  store.dispose()
})
</script>

<template>
  <HotlistChrome>
    <ErrorCard v-if="store.error" :message="store.error" :retry="() => store.loadList()" />
    <LoadingCard v-if="store.loading && !store.ready" message="加载默认规则…" />
    <template v-else-if="store.ready">
      <p class="dp-lede">
        用「订阅榜单」和「链接订阅」新建订阅时复制一份这里的规则，之后各管各的：改这里，已有订阅不受影响；要同步，用右侧「应用到已有订阅…」。Telegram 里建的订阅不用这里的规则。
      </p>

      <div class="dp-layout">
        <RuleFields :rules="dirty.current" id-prefix="df" variant="cards" @set="onSet" />

        <aside class="dp-aside">
          <section class="dp-preview m-card" aria-labelledby="dpPreviewTitle">
            <header class="dp-preview-head">
              <h2 id="dpPreviewTitle">规则预览</h2>
              <span v-if="dirtyActive" class="dp-draft">未保存</span>
            </header>
            <RuleTags :tags="previewTags" />
            <p class="dp-preview-note">每次检查扫描榜单前 {{ previewScan }} 名，符合规则、没被忽略的条目自动建 MediaHelp 订阅。</p>

            <div class="dp-apply">
              <h3>已有订阅</h3>
              <p class="dp-apply-hint">{{ applyHint }}</p>
              <button type="button" class="m-btn m-btn-glass dp-apply-btn" data-action="apply-defaults" :disabled="dirtyActive || !subs.length" @click="openApply">
                <Icon name="sliders" :size="15" />应用到已有订阅…
              </button>
            </div>
          </section>
        </aside>
      </div>

      <div
        id="hlDirtyDock"
        class="hl-dirty-dock"
        :class="{ 'is-visible': dirtyActive }"
        role="region"
        aria-label="未保存的改动"
        :aria-hidden="dirtyActive ? undefined : 'true'"
      >
        <div class="hl-dirty-dock-info">
          <p class="hl-dirty-dock-title">
            <b id="hlDirtyCount" class="m-num">{{ dirtyDiffCount }}</b>
            项未保存
          </p>
          <p class="hl-dirty-dock-sub">保存后只影响之后新建的订阅</p>
        </div>
        <button type="button" class="m-btn m-btn-ghost m-btn-sm" data-action="discard-defaults" :disabled="saving" @click="onDiscard">放弃</button>
        <button type="button" class="m-btn m-btn-primary m-btn-sm" data-action="save-defaults" :disabled="saving || !!invalid.length" :aria-busy="saving || undefined" @click="onSave">
          <Icon name="check" :size="14" />{{ saving ? '保存中…' : '保存' }}
        </button>
      </div>
    </template>

    <ApplyDefaultsDrawer
      :open="applyOpen"
      :subs="applySubs"
      :defaults="applyDefaults"
      :title-of="titleOf"
      :run="runApply"
      :pref-chat-id="store.prefChatId"
      @close="applyOpen = false"
      @done="onApplyDone"
    />
  </HotlistChrome>
</template>
<style scoped>
.dp-lede {
  max-width: 860px;
  margin: -4px 0 18px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--m-text-3);
}
/* 左侧三张规则卡，右侧粘性预览；底部留出浮条的高度 */
.dp-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 20px;
  align-items: start;
  padding-bottom: 72px;
}
.dp-aside {
  position: sticky;
  top: 86px;
}
.dp-preview {
  padding: 18px 18px 16px;
  overflow: hidden;
}
/* 预览卡左上角一点 accent 色晕，和左侧表单卡区分开 */
.dp-preview::before {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: radial-gradient(120% 70% at 0% 0%, color-mix(in srgb, var(--accent) 10%, transparent), transparent 60%);
}
.dp-preview > * {
  position: relative;
}
.dp-preview-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.dp-preview-head h2 {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
}
.dp-draft {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 7px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 12%, transparent);
}
.dp-preview-note {
  margin-top: 12px;
  font-size: var(--fs-xs);
  line-height: 1.6;
  color: var(--m-text-3);
}
.dp-apply {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--m-line);
}
.dp-apply h3 {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-2);
}
.dp-apply-hint {
  margin-top: 4px;
  font-size: var(--fs-xs);
  line-height: 1.6;
  color: var(--m-text-3);
}
.m-btn.m-btn.dp-apply-btn {
  width: 100%;
  margin-top: 12px;
}
/* 未保存浮条：右下角玻璃条，收起时移出视口并 visibility:hidden（按钮不留在 Tab 顺序里） */
.hl-dirty-dock {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 900;
  width: 420px;
  max-width: calc(100vw - 48px);
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 12px 12px 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--m-line-2);
  background: var(--m-glass-bar);
  backdrop-filter: blur(18px) saturate(1.4);
  -webkit-backdrop-filter: blur(18px) saturate(1.4);
  box-shadow: var(--m-card-shadow-hover);
  transform: translateY(calc(100% + 32px));
  opacity: 0;
  visibility: hidden;
  transition:
    transform 240ms var(--easing),
    opacity 200ms var(--easing),
    visibility 0s linear 240ms;
}
.hl-dirty-dock.is-visible {
  transform: none;
  opacity: 1;
  visibility: visible;
  transition:
    transform 240ms var(--easing),
    opacity 200ms var(--easing);
}
.hl-dirty-dock-info {
  flex: 1;
  min-width: 0;
}
.hl-dirty-dock-title {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.hl-dirty-dock-title b {
  color: var(--accent-text, var(--accent));
}
.hl-dirty-dock-sub {
  margin-top: 1px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
@media (max-width: 1024px) {
  .dp-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .dp-aside {
    position: static;
  }
}
@media (max-width: 768px) {
  .hl-dirty-dock {
    left: 12px;
    right: 12px;
    bottom: 12px;
    width: auto;
    max-width: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .hl-dirty-dock,
  .hl-dirty-dock.is-visible {
    transition: none;
  }
}
</style>
