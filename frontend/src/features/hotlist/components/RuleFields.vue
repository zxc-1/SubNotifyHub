<script setup lang="ts">
// features/hotlist/components/RuleFields.vue —— 规则表单（新订阅默认规则页三张卡、编辑规则抽屉三节）
// 只管 MANAGED_RULE_KEYS 里的字段；类型标签等只能在 Telegram 里改的规则由调用方原样保留。
// 与后端 read_auto_rules 对齐：只写偏离缺省的值，回到缺省（不限 / 无评分照常 / 详情缺失时拦截）就删键。
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import KeywordInput from './KeywordInput.vue'
import type { AutoRules } from '../api'
import { ruleValidationErrors, scanWindow } from '../hotlistView'

const props = withDefaults(
  defineProps<{
    rules: AutoRules
    /** 控件 id 前缀（df / edit），e2e 按 id 定位 */
    idPrefix: string
    /** cards：页面上的三张卡（h2）；plain：抽屉里的三节（h3） */
    variant?: 'cards' | 'plain'
    /** 订阅自己的 page_size（TG 端可改）；默认规则没有，按 20 算 */
    pageSize?: number | null
  }>(),
  { variant: 'cards', pageSize: null },
)
const emit = defineEmits<{ set: [field: keyof AutoRules, value: AutoRules[keyof AutoRules] | undefined] }>()

function set<K extends keyof AutoRules>(field: K, value: AutoRules[K] | undefined): void {
  emit('set', field, value)
}

const RATINGS = [6, 6.5, 7, 7.5, 8, 8.5, 9]
const TOP_NS = [5, 10, 20, 30, 50, 100]
const MEDIA = [
  { value: undefined, label: '不限' },
  { value: 'movie', label: '电影' },
  { value: 'tv', label: '剧集' },
] as const
// 豆瓣榜单会收录明年上映的条目
const NEXT_YEAR = new Date().getFullYear() + 1
const YEARS = Array.from({ length: NEXT_YEAR - 1950 + 1 }, (_, i) => NEXT_YEAR - i)

// 预设之外的值（旧版本或 Telegram 写入）补进选项，不让下拉框显示成「不限」
function withCurrent(presets: number[], current: number | null, desc = false): number[] {
  if (current == null || presets.includes(current)) return presets
  return [...presets, current].sort((a, b) => (desc ? b - a : a - b))
}
const num = (v: unknown): number | null => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v))
const words = (v: unknown): string[] => (Array.isArray(v) ? v.map((x) => String(x ?? '').trim()).filter(Boolean) : [])

const rating = computed(() => num(props.rules.min_rating))
// auto_top_n 缺省或 null 表示不限；非法旧值仍由下方校验明确提示。
const topN = computed(() => (Number(props.rules.auto_top_n) > 0 ? Number(props.rules.auto_top_n) : null))
const yearMin = computed(() => num(props.rules.year_min))
const yearMax = computed(() => num(props.rules.year_max))
const ratingOptions = computed(() => withCurrent(RATINGS, rating.value))
const topNOptions = computed(() => withCurrent(TOP_NS, topN.value))
const yearMinOptions = computed(() => withCurrent(YEARS, yearMin.value, true))
const yearMaxOptions = computed(() => withCurrent(YEARS, yearMax.value, true))
const media = computed(() => (props.rules.media === 'movie' || props.rules.media === 'tv' ? props.rules.media : undefined))
const blockUnrated = computed(() => !!props.rules.block_unrated)
const strict = computed(() => props.rules.strict_meta !== false)
const kwWhite = computed(() => words(props.rules.kw_white))
const kwBlack = computed(() => words(props.rules.kw_black))

const heading = computed(() => (props.variant === 'cards' ? 'h2' : 'h3'))
const invalid = computed(() => ruleValidationErrors(props.rules))
const hintId = (name: string) => `${props.idPrefix}${name}Hint`

const ratingHint = computed(() => (rating.value == null ? '不按评分筛选' : `豆瓣评分低于 ${rating.value} 分的不建订阅`))
const unratedIdle = computed(() => blockUnrated.value && rating.value == null)
const unratedHint = computed(() => {
  if (rating.value == null) return blockUnrated.value ? '没设最低评分，这一项不起作用' : '设了最低评分才起作用'
  return blockUnrated.value ? '还没有评分的先跳过，有了评分再判断' : '还没有评分的照常建订阅'
})
const topNHint = computed(() => {
  const scanned = scanWindow(props.rules, props.pageSize)
  const n = topN.value
  return n && n < scanned ? `每次检查扫描前 ${scanned} 名，只给前 ${n} 名建订阅` : `每次检查扫描前 ${scanned} 名`
})
const yearInverted = computed(() => yearMin.value != null && yearMax.value != null && yearMin.value > yearMax.value)
// 与 rules.py needs_subject_meta 一致：这些规则要先抓豆瓣条目详情
const needsMeta = computed(() => !!media.value || yearMin.value != null || yearMax.value != null || words(props.rules.tag_white).length > 0 || words(props.rules.tag_black).length > 0)
const strictHint = computed(() => {
  if (!needsMeta.value) return '设了类型或年份才起作用'
  return strict.value ? '抓不到条目详情时不建订阅' : '抓不到条目详情时照常建订阅'
})

function onNumber(field: 'min_rating' | 'auto_top_n' | 'year_min' | 'year_max', e: Event): void {
  const raw = (e.target as HTMLSelectElement).value
  emit('set', field, raw === '' ? undefined : Number(raw))
}
// 两个开关都只在偏离缺省时写值：block_unrated 缺省放行，strict_meta 缺省拦截
function onBlockUnrated(e: Event): void {
  set('block_unrated', (e.target as HTMLInputElement).checked ? true : undefined)
}
function onStrict(e: Event): void {
  set('strict_meta', (e.target as HTMLInputElement).checked ? undefined : false)
}
</script>

<template>
  <div class="rf" :class="`is-${variant}`">
    <p v-if="invalid.length" class="rf-hint is-warn" role="alert">{{ invalid.join('；') }}。请修正后再保存。</p>
    <section class="rf-group" :class="{ 'm-card': variant === 'cards' }">
      <header class="rf-head">
        <span class="rf-icon" aria-hidden="true"><Icon name="star" :size="16" /></span>
        <div>
          <component :is="heading" class="rf-title">质量门槛</component>
          <p class="rf-desc">按豆瓣评分和榜单名次挑条目</p>
        </div>
      </header>

      <div class="rf-row">
        <div class="rf-label">
          <label :for="`${idPrefix}MinRating`">最低评分</label>
          <p :id="hintId('MinRating')" class="rf-hint">{{ ratingHint }}</p>
        </div>
        <select
          :id="`${idPrefix}MinRating`"
          class="m-select rf-select"
          :value="rating == null ? '' : String(rating)"
          :aria-describedby="hintId('MinRating')"
          @change="onNumber('min_rating', $event)"
        >
          <option value="">不限</option>
          <option v-for="v in ratingOptions" :key="v" :value="String(v)">{{ v }} 分及以上</option>
        </select>
      </div>

      <div class="rf-row is-switch">
        <div class="rf-label">
          <label :for="`${idPrefix}BlockUnrated`">拦截无评分条目</label>
          <p :id="hintId('BlockUnrated')" class="rf-hint" :class="{ 'is-warn': unratedIdle }">{{ unratedHint }}</p>
        </div>
        <input
          :id="`${idPrefix}BlockUnrated`"
          type="checkbox"
          role="switch"
          class="m-switch"
          :checked="blockUnrated"
          :aria-describedby="hintId('BlockUnrated')"
          @change="onBlockUnrated"
        />
      </div>

      <div class="rf-row">
        <div class="rf-label">
          <label :for="`${idPrefix}TopN`">只取前 N 名</label>
          <p :id="hintId('TopN')" class="rf-hint">{{ topNHint }}</p>
        </div>
        <select
          :id="`${idPrefix}TopN`"
          class="m-select rf-select"
          :value="topN == null ? '' : String(topN)"
          :aria-describedby="hintId('TopN')"
          @change="onNumber('auto_top_n', $event)"
        >
          <option value="">全部名次</option>
          <option v-for="v in topNOptions" :key="v" :value="String(v)">前 {{ v }} 名</option>
        </select>
      </div>
    </section>

    <section class="rf-group" :class="{ 'm-card': variant === 'cards' }">
      <header class="rf-head">
        <span class="rf-icon" aria-hidden="true"><Icon name="sliders" :size="16" /></span>
        <div>
          <component :is="heading" class="rf-title">范围</component>
          <p class="rf-desc">按类型和上映年份筛选；要先抓豆瓣条目详情，条目多时检查会慢一些</p>
        </div>
      </header>

      <div class="rf-row">
        <div class="rf-label">
          <span :id="`${idPrefix}MediaLabel`" class="rf-label-text">类型</span>
          <p class="rf-hint">按豆瓣标注的电影 / 剧集判断</p>
        </div>
        <div :id="`${idPrefix}Media`" class="m-seg is-sm rf-seg" role="group" :aria-labelledby="`${idPrefix}MediaLabel`">
          <button
            v-for="m in MEDIA"
            :key="m.label"
            type="button"
            :data-value="m.value ?? ''"
            :class="{ 'is-active': media === m.value }"
            :aria-pressed="media === m.value"
            @click="set('media', m.value)"
          >
            {{ m.label }}
          </button>
        </div>
      </div>

      <div class="rf-row">
        <div class="rf-label">
          <label :for="`${idPrefix}YearMin`">上映年份</label>
          <p :id="hintId('Year')" class="rf-hint" :class="{ 'is-warn': yearInverted }">
            {{ yearInverted ? '起始年份晚于结束年份，没有条目能通过' : '只要这个年份范围内上映的' }}
          </p>
        </div>
        <div class="rf-range">
          <select
            :id="`${idPrefix}YearMin`"
            class="m-select"
            aria-label="上映年份（起）"
            :value="yearMin == null ? '' : String(yearMin)"
            :aria-invalid="yearInverted"
            :aria-describedby="hintId('Year')"
            @change="onNumber('year_min', $event)"
          >
            <option value="">不限</option>
            <option v-for="y in yearMinOptions" :key="y" :value="String(y)">{{ y }}</option>
          </select>
          <span class="rf-range-sep" aria-hidden="true">至</span>
          <select
            :id="`${idPrefix}YearMax`"
            class="m-select"
            aria-label="上映年份（止）"
            :value="yearMax == null ? '' : String(yearMax)"
            :aria-invalid="yearInverted"
            :aria-describedby="hintId('Year')"
            @change="onNumber('year_max', $event)"
          >
            <option value="">不限</option>
            <option v-for="y in yearMaxOptions" :key="y" :value="String(y)">{{ y }}</option>
          </select>
        </div>
      </div>

      <div class="rf-row is-switch">
        <div class="rf-label">
          <label :for="`${idPrefix}Strict`">详情缺失时拦截</label>
          <p :id="hintId('Strict')" class="rf-hint">{{ strictHint }}</p>
        </div>
        <input
          :id="`${idPrefix}Strict`"
          type="checkbox"
          role="switch"
          class="m-switch"
          :checked="strict"
          :aria-describedby="hintId('Strict')"
          @change="onStrict"
        />
      </div>
    </section>

    <section class="rf-group" :class="{ 'm-card': variant === 'cards' }">
      <header class="rf-head">
        <span class="rf-icon" aria-hidden="true"><Icon name="search" :size="16" /></span>
        <div>
          <component :is="heading" class="rf-title">标题关键词</component>
          <p class="rf-desc">按片名文字匹配，不是按影片类型；不区分大小写</p>
        </div>
      </header>

      <div class="rf-kw">
        <div class="rf-kw-field">
          <label class="rf-kw-label" :for="`${idPrefix}KwWhite`">标题包含任一</label>
          <KeywordInput
            :id="`${idPrefix}KwWhite`"
            label="标题包含任一"
            placeholder="如：哈利·波特，回车添加"
            :model-value="kwWhite"
            @update:model-value="(v) => set('kw_white', v.length ? v : undefined)"
          />
          <p class="rf-hint">留空不限；填了以后，片名里没有这些词的都不建订阅</p>
        </div>
        <div class="rf-kw-field">
          <label class="rf-kw-label" :for="`${idPrefix}KwBlack`">标题不含</label>
          <KeywordInput
            :id="`${idPrefix}KwBlack`"
            label="标题不含"
            placeholder="如：花絮，回车添加"
            :model-value="kwBlack"
            @update:model-value="(v) => set('kw_black', v.length ? v : undefined)"
          />
          <p class="rf-hint">片名含任一个词就不建订阅</p>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.rf {
  display: flex;
  flex-direction: column;
}
.rf.is-cards {
  gap: 16px;
}
.rf-group {
  min-width: 0;
}
.rf.is-cards .rf-group {
  padding: 18px 20px 6px;
}
.rf.is-plain .rf-group + .rf-group {
  margin-top: 22px;
  padding-top: 20px;
  border-top: 1px solid var(--m-line);
}
.rf-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 6px;
}
.rf-icon {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  color: var(--accent-2);
  background: color-mix(in srgb, var(--accent-2) 12%, transparent);
  box-shadow: 0 0 16px -6px var(--accent-2);
}
.rf-title {
  font-size: var(--fs-md);
  font-weight: 600;
  line-height: 1.35;
  color: var(--m-text);
}
.rf-desc {
  margin-top: 2px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}

/* 设置行：左边标签 + 说明，右边控件；行与行之间一条细线 */
.rf-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px 24px;
  padding: 14px 0;
}
.rf-row + .rf-row {
  border-top: 1px solid var(--m-line);
}
.rf-label {
  min-width: 0;
}
.rf-label label,
.rf-label-text,
.rf-kw-label {
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--m-text);
}
.rf-hint {
  margin-top: 3px;
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--m-text-3);
}
.rf-hint.is-warn {
  color: var(--state-warning);
}
.rf-select {
  width: 180px;
}
.rf-range {
  display: flex;
  align-items: center;
  gap: 8px;
}
.rf-range .m-select {
  width: 112px;
}
.rf-range-sep {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}

/* 关键词：卡片里两栏并排，抽屉里上下排 */
.rf-kw {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 20px;
  padding: 10px 0 14px;
}
.rf.is-plain .rf-kw {
  grid-template-columns: minmax(0, 1fr);
}
.rf-kw-field {
  min-width: 0;
}
.rf-kw-label {
  display: block;
  margin-bottom: 8px;
}

@media (max-width: 768px) {
  .rf.is-cards .rf-group {
    padding: 16px 16px 4px;
  }
  .rf-row:not(.is-switch) {
    grid-template-columns: minmax(0, 1fr);
  }
  .rf-select {
    width: 100%;
  }
  .rf-seg {
    justify-self: start;
  }
  .rf-range .m-select {
    flex: 1;
    width: auto;
  }
  .rf-kw {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
