<script setup lang="ts">
// features/hotlist/DefaultsPage.vue —— Tab3 默认规则编辑器
// 旧版蓝本：templates/pages/admin_hotlist.html section#page-defaults + static/admin_hotlist/src/pages/defaults.js
// 区块：HotlistChrome > defaults-workspace(rail + main(header + body + impact)) + hl-dirty-dock

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'

import HotlistChrome from './components/HotlistChrome.vue'

import { useHotlistStore } from './store'
import { countInheriting, loadDeliveryPrefs, saveDeliveryPrefs, type DeliveryPrefs } from './utils'
import type { AutoRules } from './api'

import '@/styles/shared-base.css'
import './hotlist.css'

const store = useHotlistStore()
const toast = useToast()
const { dirty, dirtyDiffCount, dirtyActive, subs } = storeToRefs(store)

type SectionId = 'rating' | 'time' | 'media' | 'genre' | 'exclude' | 'threshold' | 'delivery'
interface Section {
  id: SectionId
  label: string
  icon: 'star' | 'fire' | 'film' | 'list' | 'filter' | 'activity' | 'bookmark'
}

const SECTIONS: Section[] = [
  { id: 'rating', label: '评分', icon: 'star' },
  { id: 'time', label: '年份', icon: 'fire' },
  { id: 'media', label: '媒体', icon: 'film' },
  { id: 'genre', label: '类型标签', icon: 'list' },
  { id: 'exclude', label: '排除词', icon: 'filter' },
  { id: 'threshold', label: '阈值', icon: 'activity' },
  { id: 'delivery', label: '推送策略', icon: 'bookmark' },
]

const RATING_OPTIONS = [6, 6.5, 7, 7.5, 8, 8.5, 9]
const TOPN_OPTIONS = [5, 10, 20, 50]
const YEAR_MIN_OPTIONS = [2025, 2024, 2023, 2022, 2020, 2015, 2010]
const YEAR_MAX_OPTIONS = [2026, 2025, 2024, 2023, 2022, 2020]
const REGION_OPTIONS: Array<[string, string]> = [
  ['cn', '中国'],
  ['us', '美国'],
  ['kr', '韩国'],
  ['jp', '日本'],
  ['uk', '英国'],
]
const GENRE_TAGS = ['科幻', '悬疑', '动作', '爱情', '喜剧', '剧情', '动画', '犯罪']
const EXCLUDE_TAGS = ['恐怖', '血腥', '惊悚', '战争', '纪录片']

const activeSection = ref<SectionId>('rating')
const prefs = ref<DeliveryPrefs>(loadDeliveryPrefs())
const saving = ref(false)

const impactCount = computed(() => countInheriting(subs.value))

function read<K extends keyof AutoRules>(field: K): AutoRules[K] | undefined {
  return dirty.value.current[field]
}

function writeField<K extends keyof AutoRules>(field: K, value: AutoRules[K] | undefined): void {
  store.setDirtyField(field, value)
}

function selectValue(field: keyof AutoRules, event: Event): void {
  const v = (event.target as HTMLSelectElement).value
  if (!v) {
    writeField(field, undefined)
    return
  }
  if (field === 'min_rating') {
    writeField(field, parseFloat(v) as AutoRules[typeof field])
  } else if (field === 'auto_top_n' || field === 'year_min' || field === 'year_max') {
    writeField(field, parseInt(v, 10) as AutoRules[typeof field])
  } else {
    writeField(field, v as AutoRules[typeof field])
  }
}

function checkValue(field: keyof AutoRules, event: Event): void {
  const checked = (event.target as HTMLInputElement).checked
  writeField(field, (checked ? true : undefined) as AutoRules[typeof field])
}

function toggleTag(field: 'kw_white' | 'kw_black', value: string): void {
  const cur = (read(field) as string[] | undefined) ?? []
  const next = cur.includes(value) ? cur.filter((x) => x !== value) : [...cur, value]
  writeField(field, next.length ? next : undefined)
}

function tagSelected(field: 'kw_white' | 'kw_black', value: string): boolean {
  return ((read(field) as string[] | undefined) ?? []).includes(value)
}

function onDeliveryChange(key: keyof DeliveryPrefs, event: Event): void {
  const v = (event.target as HTMLSelectElement).value as DeliveryPrefs[typeof key]
  prefs.value = { ...prefs.value, [key]: v }
  saveDeliveryPrefs(prefs.value)
  toast.info('已更新本浏览器默认偏好')
}

async function onSave(): Promise<void> {
  if (saving.value || !dirtyActive.value) return
  saving.value = true
  try {
    const r = await store.saveDirty()
    if (r.ok) toast.success('默认规则已保存')
    else toast.error(`保存失败：${r.detail ?? ''}`)
    await store.loadList()
  } finally {
    saving.value = false
  }
}

function onDiscard(): void {
  store.discardDirty()
  toast.info('已放弃未保存的变更')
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
    <section class="hl-tab-panel" role="tabpanel" aria-labelledby="tab-defaults">
      <div v-if="store.error" class="empty-state">
        <h2>加载失败</h2>
        <p>{{ store.error }}</p>
        <button type="button" class="btn btn-secondary" @click="store.loadList()">重试</button>
      </div>
      <div v-else-if="store.loading && !store.ready" class="empty-state">
        <h2>加载中…</h2>
      </div>
      <div v-else class="defaults-workspace" id="defaultsWorkspace">
        <aside class="defaults-rail" role="navigation" aria-label="默认规则分组">
          <button
            v-for="s in SECTIONS"
            :key="s.id"
            type="button"
            class="defaults-rail-item"
            :class="{ active: s.id === activeSection }"
            :data-section="s.id"
            @click="activeSection = s.id"
          >
            <svg
              v-if="s.icon === 'star'"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <polygon
                points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"
              />
            </svg>
            <svg
              v-else-if="s.icon === 'fire'"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path
                d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"
              />
            </svg>
            <svg
              v-else-if="s.icon === 'film'"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <rect x="2" y="2" width="20" height="20" rx="2" ry="2" />
              <line x1="7" y1="2" x2="7" y2="22" />
              <line x1="17" y1="2" x2="17" y2="22" />
              <line x1="2" y1="12" x2="22" y2="12" />
              <line x1="2" y1="7" x2="7" y2="7" />
              <line x1="2" y1="17" x2="7" y2="17" />
              <line x1="17" y1="17" x2="22" y2="17" />
              <line x1="17" y1="7" x2="22" y2="7" />
            </svg>
            <svg
              v-else-if="s.icon === 'list'"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <line x1="8" y1="6" x2="21" y2="6" />
              <line x1="8" y1="12" x2="21" y2="12" />
              <line x1="8" y1="18" x2="21" y2="18" />
              <line x1="3" y1="6" x2="3.01" y2="6" />
              <line x1="3" y1="12" x2="3.01" y2="12" />
              <line x1="3" y1="18" x2="3.01" y2="18" />
            </svg>
            <svg
              v-else-if="s.icon === 'filter'"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" />
            </svg>
            <svg
              v-else-if="s.icon === 'activity'"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
            </svg>
            <svg
              v-else
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
            </svg>
            <span>{{ s.label }}</span>
          </button>
        </aside>

        <div class="defaults-main">
          <div class="defaults-header">
            <h2>全局默认规则</h2>
            <p>
              新订阅默认继承这些规则，单订阅可覆盖。当前 <b>{{ impactCount }}</b> 个订阅继承默认。
            </p>
          </div>

          <div id="defaultsBody">
            <template v-if="activeSection === 'rating'">
              <div class="defaults-grid">
                <div class="form-group">
                  <label class="form-label" for="dfMinRating">最低评分</label>
                  <select
                    id="dfMinRating"
                    class="form-select"
                    data-field="min_rating"
                    :value="String(read('min_rating') ?? '')"
                    @change="selectValue('min_rating', $event)"
                  >
                    <option value="">不限</option>
                    <option v-for="v in RATING_OPTIONS" :key="v" :value="String(v)">
                      {{ v }} 以上
                    </option>
                  </select>
                </div>
              </div>
              <p class="form-hint">
                命中评分阈值后才会推送 (无评分条目走"阈值"段的"过滤无评分"开关)。
              </p>
            </template>

            <template v-else-if="activeSection === 'time'">
              <div class="defaults-grid">
                <div class="form-group">
                  <label class="form-label" for="dfYearMin">年份（起）</label>
                  <select
                    id="dfYearMin"
                    class="form-select"
                    data-field="year_min"
                    :value="String(read('year_min') ?? '')"
                    @change="selectValue('year_min', $event)"
                  >
                    <option value="">不限</option>
                    <option v-for="v in YEAR_MIN_OPTIONS" :key="v" :value="String(v)">
                      {{ v }}
                    </option>
                  </select>
                </div>
                <div class="form-group">
                  <label class="form-label" for="dfYearMax">年份（止）</label>
                  <select
                    id="dfYearMax"
                    class="form-select"
                    data-field="year_max"
                    :value="String(read('year_max') ?? '')"
                    @change="selectValue('year_max', $event)"
                  >
                    <option value="">不限</option>
                    <option v-for="v in YEAR_MAX_OPTIONS" :key="v" :value="String(v)">
                      {{ v }}
                    </option>
                  </select>
                </div>
              </div>
            </template>

            <template v-else-if="activeSection === 'media'">
              <div class="defaults-grid">
                <div class="form-group">
                  <label class="form-label" for="dfMedia">媒体类型</label>
                  <select
                    id="dfMedia"
                    class="form-select"
                    data-field="media"
                    :value="String(read('media') ?? '')"
                    @change="selectValue('media', $event)"
                  >
                    <option value="">不限</option>
                    <option value="movie">电影</option>
                    <option value="tv">剧集</option>
                  </select>
                </div>
                <div class="form-group">
                  <label class="form-label" for="dfRegion">地区</label>
                  <select
                    id="dfRegion"
                    class="form-select"
                    data-field="region"
                    :value="String(read('region') ?? '')"
                    @change="selectValue('region', $event)"
                  >
                    <option value="">不限</option>
                    <option v-for="[v, l] in REGION_OPTIONS" :key="v" :value="v">{{ l }}</option>
                  </select>
                </div>
              </div>
            </template>

            <template v-else-if="activeSection === 'genre'">
              <div class="form-group">
                <label class="form-label">类型标签（白名单）</label>
                <div class="tag-select" id="dfGenreTags" data-field="kw_white">
                  <span
                    v-for="t in GENRE_TAGS"
                    :key="t"
                    class="tag-option"
                    :class="{ selected: tagSelected('kw_white', t) }"
                    :data-value="t"
                    role="button"
                    tabindex="0"
                    @click="toggleTag('kw_white', t)"
                    @keydown.enter="toggleTag('kw_white', t)"
                    @keydown.space.prevent="toggleTag('kw_white', t)"
                    >{{ t }}</span
                  >
                </div>
              </div>
              <p class="form-hint">命中任意一个标签即通过 (kw_white = 白名单)。</p>
            </template>

            <template v-else-if="activeSection === 'exclude'">
              <div class="form-group">
                <label class="form-label">排除关键词</label>
                <div class="tag-select" id="dfExcludeTags" data-field="kw_black">
                  <span
                    v-for="t in EXCLUDE_TAGS"
                    :key="t"
                    class="tag-option"
                    :class="{ selected: tagSelected('kw_black', t) }"
                    :data-value="t"
                    role="button"
                    tabindex="0"
                    @click="toggleTag('kw_black', t)"
                    @keydown.enter="toggleTag('kw_black', t)"
                    @keydown.space.prevent="toggleTag('kw_black', t)"
                    >{{ t }}</span
                  >
                </div>
              </div>
              <p class="form-hint">命中任意一个关键词即丢弃 (kw_black = 黑名单)。</p>
            </template>

            <template v-else-if="activeSection === 'threshold'">
              <div class="defaults-grid">
                <div class="form-group">
                  <label class="form-label" for="dfTopN">只取前 N 条</label>
                  <select
                    id="dfTopN"
                    class="form-select"
                    data-field="auto_top_n"
                    :value="String(read('auto_top_n') ?? '')"
                    @change="selectValue('auto_top_n', $event)"
                  >
                    <option value="">全部</option>
                    <option v-for="v in TOPN_OPTIONS" :key="v" :value="String(v)">
                      前 {{ v }} 条
                    </option>
                  </select>
                </div>
                <div class="form-group" style="display: flex; align-items: flex-end">
                  <label class="radio-option">
                    <input
                      type="checkbox"
                      id="dfBlockUnrated"
                      data-field="block_unrated"
                      :checked="!!read('block_unrated')"
                      @change="checkValue('block_unrated', $event)"
                    />
                    <span>过滤无评分</span>
                  </label>
                </div>
              </div>
              <p class="form-hint">数量阈值与无评分过滤。"前 N 条"按榜单原始顺序裁切。</p>
            </template>

            <template v-else-if="activeSection === 'delivery'">
              <div class="defaults-grid">
                <div class="form-group">
                  <label class="form-label" for="dfDefaultMode">新增订阅默认推送模式</label>
                  <select
                    id="dfDefaultMode"
                    class="form-select"
                    data-delivery="mode"
                    :value="prefs.mode"
                    @change="onDeliveryChange('mode', $event)"
                  >
                    <option value="incremental">增量推送</option>
                    <option value="digest">每日摘要</option>
                  </select>
                </div>
                <div class="form-group">
                  <label class="form-label" for="dfDefaultPolicy">新增订阅默认策略</label>
                  <select
                    id="dfDefaultPolicy"
                    class="form-select"
                    data-delivery="sub_policy"
                    :value="prefs.sub_policy"
                    @change="onDeliveryChange('sub_policy', $event)"
                  >
                    <option value="new_only">仅新增</option>
                    <option value="paged">分页回溯</option>
                  </select>
                </div>
              </div>
              <p class="form-hint">
                这两项仅作用于"添加订阅"对话框默认值, 保存在本浏览器 (localStorage)。后端
                default-rules 仅保存 auto_rules。
              </p>
            </template>
          </div>

          <div
            class="defaults-impact"
            id="dfPreview"
            :style="{ display: dirtyActive ? '' : 'none' }"
          >
            <template v-if="dirtyActive">
              保存后将作用于 <b>{{ impactCount }}</b> 个继承默认的订阅。
            </template>
          </div>
        </div>
      </div>

      <div
        class="hl-dirty-dock"
        id="hlDirtyDock"
        role="region"
        aria-label="未保存变更"
        :class="{ 'is-visible': dirtyActive }"
      >
        <div class="hl-dirty-dock-info">
          <div class="hl-dirty-dock-title">
            <b id="hlDirtyCount">{{ dirtyDiffCount }}</b> 项未保存
          </div>
          <div class="hl-dirty-dock-sub">
            预计影响 <b id="hlImpact">{{ impactCount }}</b> 个订阅
          </div>
        </div>
        <div class="hl-dirty-dock-actions">
          <button
            type="button"
            class="btn btn-sm btn-danger-ghost"
            data-action="discard-defaults"
            @click="onDiscard"
          >
            放弃
          </button>
          <button
            type="button"
            class="btn btn-sm btn-primary"
            data-action="save-defaults"
            :disabled="saving"
            @click="onSave"
          >
            <svg
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              viewBox="0 0 24 24"
              aria-hidden="true"
            >
              <path d="M5 13l4 4L19 7" />
            </svg>
            {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </section>
  </HotlistChrome>
</template>

<style scoped>
/* 默认规则编辑器私有样式（原 hotlist.css defaults 段 + dock 段迁入，去 .legacy-page-hotlist 前缀）。
   defaults-workspace/rail/main + hl-dirty-dock 均在本页 HotlistChrome slot 内（无 Teleport），
   scoped data-v 可命中且全局 token / --glass-bg-strong 继承正常。
   .btn* / .form-* / .chip 为共享原子留全局；dock 的 backdrop-filter 玻璃态横切层
   （与 topbar / modal-overlay / hl-drawer 耦合）仍由 hotlist.css responsive 段全局提供。 */
.defaults-workspace {
  display: grid;
  grid-template-columns: 1fr;
  gap: 24px;
  align-items: start;
}
.defaults-rail {
  position: static;
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 8px;
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: none;
  overflow-y: auto;
}
.defaults-rail-item {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 12px;
  border-radius: var(--radius-sm);
  color: var(--muted);
  font-size: var(--fs-base);
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
  background: transparent;
  border: none;
  text-align: left;
}
.defaults-rail-item:hover {
  color: var(--text);
  background: rgba(255, 255, 255, 0.04);
}
.defaults-rail-item.active {
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 14%, transparent), color-mix(in srgb, var(--accent-2) 6%, transparent));
  color: var(--accent-text);
  font-weight: 600;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 25%, transparent);
}
.defaults-rail-item svg {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
}
.defaults-main {
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 20px 22px;
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.defaults-header {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.defaults-header h2 {
  font-size: 17px;
  font-weight: 600;
  color: var(--text);
}
.defaults-header p {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.defaults-header b {
  color: var(--accent-text);
  font-variant-numeric: tabular-nums;
  margin: 0 2px;
}
.defaults-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 14px;
}
.defaults-impact {
  margin-top: 4px;
  font-size: var(--fs-base);
  color: var(--muted);
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--accent) 6%, transparent);
  border: 1px dashed color-mix(in srgb, var(--accent) 25%, transparent);
}
.defaults-impact b {
  color: var(--accent-text);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  margin: 0 2px;
}
.hl-dirty-dock {
  position: fixed;
  right: 12px;
  bottom: 12px;
  left: 12px;
  max-width: none;
  padding: 12px 14px;
  background: var(--glass-bg-strong);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  z-index: var(--z-dock);
  display: flex;
  align-items: center;
  gap: 10px;
  transform: translateY(120%);
  opacity: 0;
  transition:
    transform 240ms var(--easing),
    opacity 200ms var(--easing);
}
.hl-dirty-dock.is-visible {
  transform: translateY(0);
  opacity: 1;
}
.hl-dirty-dock-info {
  flex: 1;
  min-width: 0;
}
.hl-dirty-dock-title {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
  line-height: 1.2;
}
.hl-dirty-dock-title b {
  color: var(--accent-text);
  font-variant-numeric: tabular-nums;
  margin-right: 2px;
}
.hl-dirty-dock-sub {
  font-size: var(--fs-xs);
  color: var(--muted);
  margin-top: 2px;
}
.hl-dirty-dock-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}
.hl-dirty-dock .btn-sm svg {
  width: 13px;
  height: 13px;
}
@media (min-width: 768px) {
  .hl-dirty-dock {
    right: 24px;
    bottom: 24px;
    left: auto;
    width: var(--hl-dock-w);
    max-width: calc(100vw - 48px);
  }
}
@media (min-width: 1024px) {
  .defaults-workspace {
    grid-template-columns: 220px 1fr;
  }
  .defaults-rail {
    position: sticky;
    top: 90px;
    max-height: calc(100vh - 110px);
  }
}
</style>
