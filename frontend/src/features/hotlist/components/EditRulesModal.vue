<script setup lang="ts">
// components/EditRulesModal.vue —— 编辑订阅规则
// 旧版蓝本：templates/pages/admin_hotlist.html #editRulesModal + static/admin_hotlist/src/pages/mysubs/editRulesModal.js
// 区块：modal-overlay > modal.modal-wide > modal-header/body/footer; form-row > form-group + form-label + form-select; tag-select > tag-option; radio-option

import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useDialogA11y } from '@/composables/useDialogA11y'
import type { AutoRules, Subscription } from '../api'

interface Props {
  open: boolean
  sub: Subscription | null
  title: string
}

const props = defineProps<Props>()
const emit = defineEmits<{
  close: []
  save: [patch: { notify_new_items: boolean; auto_rules: AutoRules; top_n?: number }]
}>()

const dialogRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => props.open,
  container: dialogRef,
  onClose: () => emit('close'),
  lockScroll: false,
})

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

interface FormState {
  minRating: string
  topN: string
  yearMin: string
  yearMax: string
  media: string
  region: string
  kwWhite: string[]
  kwBlack: string[]
  blockUnrated: boolean
  notifyNew: boolean
}

function emptyForm(): FormState {
  return {
    minRating: '',
    topN: '',
    yearMin: '',
    yearMax: '',
    media: '',
    region: '',
    kwWhite: [],
    kwBlack: [],
    blockUnrated: false,
    notifyNew: true,
  }
}

const form = ref<FormState>(emptyForm())
const saving = ref(false)

watch(
  () => [props.open, props.sub] as const,
  ([open, sub]) => {
    if (typeof document !== 'undefined') {
      document.body.classList.toggle('modal-open', !!open)
    }
    if (!open || !sub) return
    const filters = sub.filters ?? {}
    const rules = filters.auto_rules ?? {}
    form.value = {
      minRating: rules.min_rating != null ? String(rules.min_rating) : '',
      topN:
        rules.auto_top_n != null
          ? String(rules.auto_top_n)
          : filters.top_n != null
            ? String(filters.top_n)
            : '',
      yearMin: rules.year_min != null ? String(rules.year_min) : '',
      yearMax: rules.year_max != null ? String(rules.year_max) : '',
      media: rules.media ?? '',
      region: rules.region ?? '',
      kwWhite: [...(rules.kw_white ?? [])],
      kwBlack: [...(rules.kw_black ?? [])],
      blockUnrated: !!rules.block_unrated,
      notifyNew: filters.notify_new_items !== false,
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.body.classList.remove('modal-open')
})

function toggleWhite(t: string): void {
  const i = form.value.kwWhite.indexOf(t)
  if (i >= 0) form.value.kwWhite.splice(i, 1)
  else form.value.kwWhite.push(t)
}
function toggleBlack(t: string): void {
  const i = form.value.kwBlack.indexOf(t)
  if (i >= 0) form.value.kwBlack.splice(i, 1)
  else form.value.kwBlack.push(t)
}

function collect(): { notify_new_items: boolean; auto_rules: AutoRules; top_n?: number } {
  const f = form.value
  const auto: AutoRules = {}
  const minRating = parseFloat(f.minRating)
  const topN = parseInt(f.topN, 10)
  const yearMin = parseInt(f.yearMin, 10)
  const yearMax = parseInt(f.yearMax, 10)
  if (Number.isFinite(minRating)) auto.min_rating = minRating
  if (Number.isFinite(topN)) auto.auto_top_n = topN
  if (Number.isFinite(yearMin)) auto.year_min = yearMin
  if (Number.isFinite(yearMax)) auto.year_max = yearMax
  if (f.media === 'movie' || f.media === 'tv') auto.media = f.media
  if (f.region) auto.region = f.region
  if (f.kwWhite.length) auto.kw_white = [...f.kwWhite]
  if (f.kwBlack.length) auto.kw_black = [...f.kwBlack]
  if (f.blockUnrated) auto.block_unrated = true

  const out: { notify_new_items: boolean; auto_rules: AutoRules; top_n?: number } = {
    notify_new_items: !!f.notifyNew,
    auto_rules: Object.keys(auto).length ? auto : {},
  }
  if (Number.isFinite(topN)) out.top_n = topN
  return out
}

function onBackdrop(e: MouseEvent): void {
  if (e.target === e.currentTarget) emit('close')
}

async function onSubmit(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    emit('save', collect())
  } finally {
    saving.value = false
  }
}

const dialogTitle = computed(() => `编辑规则 · ${props.title}`)
const submitLabel = computed(() => (saving.value ? '保存中…' : '保存'))
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="legacy-page legacy-page-hotlist">
      <div
        class="modal-overlay open"
        id="editRulesModal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="editRulesTitle"
        @click="onBackdrop"
      >
        <div ref="dialogRef" class="modal modal-wide" tabindex="-1">
          <div class="modal-header">
            <h2 id="editRulesTitle">{{ dialogTitle }}</h2>
            <button type="button" class="modal-close" aria-label="关闭" @click="emit('close')">
              &times;
            </button>
          </div>
          <div class="modal-body">
            <div class="form-row">
              <div class="form-group">
                <label class="form-label" for="editMinRating">最低评分</label>
                <select id="editMinRating" class="form-select" v-model="form.minRating">
                  <option value="">不限</option>
                  <option v-for="v in RATING_OPTIONS" :key="v" :value="String(v)">
                    {{ v }} 以上
                  </option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label" for="editTopN">只取前 N 条</label>
                <select id="editTopN" class="form-select" v-model="form.topN">
                  <option value="">全部</option>
                  <option v-for="v in TOPN_OPTIONS" :key="v" :value="String(v)">
                    前 {{ v }} 条
                  </option>
                </select>
              </div>
            </div>

            <div class="form-row">
              <div class="form-group">
                <label class="form-label" for="editYearMin">年份（起）</label>
                <select id="editYearMin" class="form-select" v-model="form.yearMin">
                  <option value="">不限</option>
                  <option v-for="v in YEAR_MIN_OPTIONS" :key="v" :value="String(v)">{{ v }}</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label" for="editYearMax">年份（止）</label>
                <select id="editYearMax" class="form-select" v-model="form.yearMax">
                  <option value="">不限</option>
                  <option v-for="v in YEAR_MAX_OPTIONS" :key="v" :value="String(v)">{{ v }}</option>
                </select>
              </div>
            </div>

            <div class="form-row">
              <div class="form-group">
                <label class="form-label" for="editMedia">媒体类型</label>
                <select id="editMedia" class="form-select" v-model="form.media">
                  <option value="">不限</option>
                  <option value="movie">电影</option>
                  <option value="tv">剧集</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label" for="editRegion">地区</label>
                <select id="editRegion" class="form-select" v-model="form.region">
                  <option value="">不限</option>
                  <option v-for="[v, l] in REGION_OPTIONS" :key="v" :value="v">{{ l }}</option>
                </select>
              </div>
            </div>

            <div class="form-group">
              <label class="form-label">类型标签（白名单）</label>
              <div class="tag-select" role="group">
                <span
                  v-for="t in GENRE_TAGS"
                  :key="t"
                  class="tag-option"
                  role="button"
                  tabindex="0"
                  :class="{ selected: form.kwWhite.includes(t) }"
                  :aria-pressed="form.kwWhite.includes(t) ? 'true' : 'false'"
                  @click="toggleWhite(t)"
                  @keydown.enter="toggleWhite(t)"
                  @keydown.space.prevent="toggleWhite(t)"
                  >{{ t }}</span
                >
              </div>
            </div>

            <div class="form-group">
              <label class="form-label">排除关键词</label>
              <div class="tag-select" role="group">
                <span
                  v-for="t in EXCLUDE_TAGS"
                  :key="t"
                  class="tag-option"
                  role="button"
                  tabindex="0"
                  :class="{ selected: form.kwBlack.includes(t) }"
                  :aria-pressed="form.kwBlack.includes(t) ? 'true' : 'false'"
                  @click="toggleBlack(t)"
                  @keydown.enter="toggleBlack(t)"
                  @keydown.space.prevent="toggleBlack(t)"
                  >{{ t }}</span
                >
              </div>
            </div>

            <div class="form-group">
              <label class="radio-option" style="display: inline-flex; margin-right: 16px">
                <input type="checkbox" v-model="form.blockUnrated" />
                <span>过滤无评分</span>
              </label>
              <label class="radio-option" style="display: inline-flex">
                <input type="checkbox" v-model="form.notifyNew" />
                <span>推送新条目</span>
              </label>
            </div>
          </div>
          <div class="modal-footer">
            <button type="button" class="btn btn-secondary" @click="emit('close')">取消</button>
            <button type="button" class="btn btn-primary" :disabled="saving" @click="onSubmit">
              {{ submitLabel }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* .modal-wide 宽度变体私有样式（从 hotlist.css 迁入）；.modal/.modal-overlay 容器与 .form-row 留全局。 */
.modal-wide {
  max-width: 720px;
}
/* .form-row 双列布局私有样式（从 hotlist.css 迁入；全仓仅 EditRulesModal 渲染）。 */
.form-row {
  display: grid;
  grid-template-columns: 1fr;
  gap: 14px;
  margin-bottom: 14px;
}
@media (min-width: 768px) {
  .form-row {
    grid-template-columns: 1fr 1fr;
  }
}
</style>
