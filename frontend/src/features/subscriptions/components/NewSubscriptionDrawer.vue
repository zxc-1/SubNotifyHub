<script setup lang="ts">
// features/subscriptions/components/NewSubscriptionDrawer.vue —— 新建订阅（设计 6.2，三步）
// 1 找作品：TMDB 搜索（类型必选，后端只回一页）或热门推荐（按页加载）。
// 2 选范围：剧集读季列表选季和每季的集（电影跳过这一步）。
// 3 存哪、怎么找：SubscriptionForm，加「建好就启用」「建好立即运行一次」。
// 默认值、网盘账号、STRM 配置、后缀在打开时一起读，第 3 步读不到时给重试。
// 提交：先在前端校验；成功发 created（页面跳详情）；409 SUBSCRIPTION_EXISTS 给已有订阅的链接；
// 422 把字段标到分区；结果未知时提示，再点一次沿用同一个请求（store 记着意图）。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { AbortError } from '@/api/errors'
import { describeMediaError } from '@/api/media/errors'
import { useMediaDirectoriesApi } from '@/api/media/directories'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type {
  CatalogSeasonSummary,
  CloudAccountView,
  StrmProfileView,
  SubscriptionCreateResult,
  SubscriptionDefaultsView,
} from '@/types/media'
import { useSubscriptionsApi, type DiscoverCollection, type MediaType } from '../api'
import { tmdbImage, workTitle, workYear, type Work } from '../catalogView'
import { ALL_SEASONS, MOVIE_SELECTION, type Selection } from '../selection'
import { useSubscriptionsStore } from '../store'
import {
  createBody,
  draftFromDefaults,
  serverErrors,
  sourceOptions,
  validateDraft,
  type DraftErrors,
  type FormDraft,
} from '../subscriptionForm'
import SeasonEpisodePicker from './SeasonEpisodePicker.vue'
import SubscriptionForm from './SubscriptionForm.vue'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; created: [result: SubscriptionCreateResult] }>()

const api = useSubscriptionsApi()
const dirs = useMediaDirectoriesApi()
const store = useSubscriptionsStore()
const caps = useMediaCapabilities()

const COLLECTIONS: Array<{ value: DiscoverCollection; label: string }> = [
  { value: 'popular-tv', label: '热门剧集' },
  { value: 'popular-movies', label: '热门电影' },
  { value: 'trending-mixed', label: '本周趋势' },
]

type Step = 1 | 2 | 3
const step = ref<Step>(1)
const controllers = new Map<string, AbortController>()

/** 同一类请求只留最新的一个；返回 null 表示被新的顶掉了 */
async function latest<T>(name: string, run: (signal: AbortSignal) => Promise<T>): Promise<T> {
  controllers.get(name)?.abort('superseded')
  const controller = new AbortController()
  controllers.set(name, controller)
  try {
    return await run(controller.signal)
  } finally {
    if (controllers.get(name) === controller) controllers.delete(name)
  }
}

// ---- 第 1 步：找作品 ----
const tab = ref<'search' | 'discover'>('search')
const searchType = ref<MediaType>('tv')
const query = ref('')
const year = ref('')
const results = ref<Work[]>([])
const searched = ref(false)
const searching = ref(false)
const searchError = ref<unknown>(null)
const collection = ref<DiscoverCollection>('popular-tv')
const discoverItems = ref<Work[]>([])
const discoverNext = ref<number | null>(null)
const discoverLoading = ref(false)
const discoverError = ref<unknown>(null)

const shown = computed(() => (tab.value === 'search' ? results.value : discoverItems.value))

async function runSearch(): Promise<void> {
  const text = query.value.trim()
  if (!text) return
  const y = Number(year.value.trim())
  const params = {
    query: text,
    media_type: searchType.value,
    ...(year.value.trim() && Number.isInteger(y) ? { year: y } : {}),
  }
  searching.value = true
  searchError.value = null
  try {
    const page = await latest('search', (signal) => api.catalogSearch(params, signal))
    results.value = page.items
    searched.value = true
  } catch (err) {
    if (!(err instanceof AbortError)) searchError.value = err
  } finally {
    searching.value = false
  }
}

async function loadDiscover(append: boolean): Promise<void> {
  const page = append ? discoverNext.value : 1
  if (page === null) return
  discoverLoading.value = true
  discoverError.value = null
  try {
    const data = await latest('discover', (signal) => api.discover(collection.value, page, signal))
    discoverItems.value = append ? [...discoverItems.value, ...data.items] : data.items
    discoverNext.value = data.next_page ?? null
  } catch (err) {
    if (!(err instanceof AbortError)) discoverError.value = err
  } finally {
    discoverLoading.value = false
  }
}

function showTab(next: 'search' | 'discover'): void {
  tab.value = next
  if (next === 'discover' && discoverItems.value.length === 0) void loadDiscover(false)
}

function setCollection(next: DiscoverCollection): void {
  if (collection.value === next) return
  collection.value = next
  discoverItems.value = []
  discoverNext.value = null
  void loadDiscover(false)
}

// ---- 第 2 步：选范围 ----
const work = ref<Work | null>(null)
const seasons = ref<CatalogSeasonSummary[]>([])
const seasonsLoading = ref(false)
const seasonsError = ref<unknown>(null)
const selection = ref<Selection>(ALL_SEASONS)
const isTv = computed(() => work.value?.media_type === 'tv')

async function loadSeasons(tmdbId: number): Promise<void> {
  seasonsLoading.value = true
  seasonsError.value = null
  try {
    const title = await latest('seasons', (signal) => api.catalogTitle('tv', tmdbId, signal))
    seasons.value = title.seasons ?? []
  } catch (err) {
    if (!(err instanceof AbortError)) seasonsError.value = err
  } finally {
    seasonsLoading.value = false
  }
}

function pick(item: Work): void {
  work.value = item
  submitError.value = null
  errors.value = {}
  if (item.media_type === 'movie') {
    selection.value = MOVIE_SELECTION
    step.value = 3
    return
  }
  selection.value = ALL_SEASONS
  seasons.value = []
  step.value = 2
  void loadSeasons(item.id)
}

function back(): void {
  if (step.value === 3 && isTv.value) step.value = 2
  else step.value = 1
}

// ---- 第 3 步：存哪、怎么找 ----
const defaults = ref<SubscriptionDefaultsView | null>(null)
const accounts = ref<CloudAccountView[]>([])
const profiles = ref<StrmProfileView[]>([])
const extensions = ref<string[]>([])
const contextLoading = ref(false)
const contextError = ref<unknown>(null)
const draft = ref<FormDraft | null>(null)
const active = ref(true)
const runNow = ref(true)
const sources = computed(() => sourceOptions(caps.data?.search_sources))

async function loadContext(): Promise<void> {
  contextLoading.value = true
  contextError.value = null
  try {
    const [d, a, p, e] = await latest('context', (signal) =>
      Promise.all([
        api.defaults(signal),
        dirs.cloudAccounts(signal),
        api.strmProfiles({ limit: 200 }, signal),
        api.videoExtensions(signal),
      ]),
    )
    defaults.value = d
    accounts.value = a
    profiles.value = p.items
    extensions.value = e
    draft.value ??= draftFromDefaults({ defaults: d, sources: sources.value })
  } catch (err) {
    if (!(err instanceof AbortError)) contextError.value = err
  } finally {
    contextLoading.value = false
  }
}

// ---- 提交 ----
const errors = ref<DraftErrors>({})
const submitting = ref(false)
const submitError = ref<{ title: string; message: string; existingId: string | null } | null>(null)

async function submit(): Promise<void> {
  const current = draft.value
  const picked = work.value
  if (!current || !picked || submitting.value) return
  const found = validateDraft(current, profiles.value)
  errors.value = found
  if (Object.keys(found).length > 0) {
    submitError.value = {
      title: '还有几处要改',
      message: Object.values(found).join('；'),
      existingId: null,
    }
    return
  }
  const title = workTitle(picked)
  const body = createBody(
    current,
    { media_type: picked.media_type, tmdb_id: picked.id, title },
    selection.value,
    { active: active.value, run_immediately: runNow.value },
  )
  submitting.value = true
  submitError.value = null
  try {
    emit('created', await store.create(body, title))
  } catch (err) {
    if (err instanceof AbortError) return
    const view = describeMediaError(err)
    if (view.code === 'VALIDATION_ERROR') errors.value = serverErrors(view.fields)
    submitError.value = { title: view.title, message: view.message, existingId: view.existingId }
  } finally {
    submitting.value = false
  }
}

function reset(): void {
  for (const controller of controllers.values()) controller.abort('closed')
  controllers.clear()
  step.value = 1
  work.value = null
  selection.value = ALL_SEASONS
  draft.value = null
  errors.value = {}
  submitError.value = null
  active.value = true
  runNow.value = true
}

watch(
  () => props.open,
  (open) => {
    reset()
    if (open) void loadContext()
  },
  { immediate: true },
)

onBeforeUnmount(reset)
</script>

<template>
  <Drawer :open="open" title="新建订阅" width="780px" @close="emit('close')">
    <ol class="nsd-steps" aria-label="新建订阅的步骤">
      <li data-step="1" :class="{ 'is-current': step === 1, 'is-done': step > 1 }">找作品</li>
      <li
        v-if="!work || isTv"
        data-step="2"
        :class="{ 'is-current': step === 2, 'is-done': step > 2 }"
      >
        选范围
      </li>
      <li data-step="3" :class="{ 'is-current': step === 3 }">存哪、怎么找</li>
    </ol>

    <div v-if="step === 1" class="nsd-find">
      <div class="m-seg is-sm" role="tablist" aria-label="找作品的方式">
        <button
          type="button"
          role="tab"
          data-tab="search"
          :class="{ 'is-active': tab === 'search' }"
          :aria-selected="tab === 'search'"
          @click="showTab('search')"
        >
          搜索
        </button>
        <button
          type="button"
          role="tab"
          data-tab="discover"
          :class="{ 'is-active': tab === 'discover' }"
          :aria-selected="tab === 'discover'"
          @click="showTab('discover')"
        >
          热门
        </button>
      </div>

      <form
        v-if="tab === 'search'"
        class="nsd-search"
        data-test="search-form"
        @submit.prevent="runSearch"
      >
        <div class="m-seg is-sm" role="group" aria-label="作品类型">
          <button
            type="button"
            data-search-type="tv"
            :class="{ 'is-active': searchType === 'tv' }"
            :aria-pressed="searchType === 'tv'"
            @click="searchType = 'tv'"
          >
            剧集
          </button>
          <button
            type="button"
            data-search-type="movie"
            :class="{ 'is-active': searchType === 'movie' }"
            :aria-pressed="searchType === 'movie'"
            @click="searchType = 'movie'"
          >
            电影
          </button>
        </div>
        <input
          v-model="query"
          class="m-input nsd-query"
          data-field="query"
          type="search"
          placeholder="片名，中英文都行"
          aria-label="片名"
          maxlength="200"
        />
        <input
          v-model="year"
          class="m-input nsd-year m-num"
          data-field="year"
          inputmode="numeric"
          placeholder="年份"
          aria-label="年份（可选）"
          maxlength="4"
        />
        <button
          type="submit"
          class="m-btn m-btn-sm m-btn-primary"
          data-test="search"
          :disabled="searching || !query.trim()"
        >
          <Icon name="search" :size="14" />{{ searching ? '搜索中…' : '搜索' }}
        </button>
      </form>
      <div v-else class="m-seg is-sm" role="group" aria-label="热门榜单">
        <button
          v-for="c in COLLECTIONS"
          :key="c.value"
          type="button"
          :data-collection="c.value"
          :class="{ 'is-active': collection === c.value }"
          :aria-pressed="collection === c.value"
          @click="setCollection(c.value)"
        >
          {{ c.label }}
        </button>
      </div>

      <p v-if="tab === 'search' && searchError" class="nsd-error" role="alert">
        搜索失败：{{ describeMediaError(searchError).message }}
      </p>
      <p v-if="tab === 'discover' && discoverError" class="nsd-error" role="alert">
        热门没读到：{{ describeMediaError(discoverError).message }}
      </p>
      <p
        v-if="tab === 'search' && searched && !searching && results.length === 0"
        class="nsd-muted"
      >
        TMDB 上没搜到，换个名字或去掉年份试试。
      </p>

      <ul v-if="shown.length > 0" class="nsd-works">
        <li v-for="item in shown" :key="`${item.media_type}:${item.id}`">
          <button
            type="button"
            class="nsd-work m-card is-interactive"
            :data-work="`${item.media_type}:${item.id}`"
            @click="pick(item)"
          >
            <MediaPoster
              :src="tmdbImage(item.poster_path, 'w185')"
              :alt="workTitle(item)"
              :kind="item.media_type"
              referrer-policy="no-referrer"
            />
            <span class="nsd-work-body">
              <span class="nsd-work-title">{{ workTitle(item) }}</span>
              <span class="nsd-work-meta m-num">
                <span v-if="workYear(item)">{{ workYear(item) }}</span>
                <span>{{ item.media_type === 'tv' ? '剧集' : '电影' }}</span>
                <span v-if="typeof item.vote_average === 'number' && item.vote_average > 0"
                  >★ {{ item.vote_average.toFixed(1) }}</span
                >
              </span>
              <span v-if="item.overview" class="nsd-work-overview">{{ item.overview }}</span>
            </span>
          </button>
        </li>
      </ul>
      <button
        v-if="tab === 'discover' && discoverNext !== null"
        type="button"
        class="m-btn m-btn-sm m-btn-glass nsd-more"
        data-test="discover-more"
        :disabled="discoverLoading"
        @click="loadDiscover(true)"
      >
        {{ discoverLoading ? '加载中…' : '加载更多' }}
      </button>
    </div>

    <template v-else-if="work">
      <header class="nsd-picked">
        <MediaPoster
          :src="tmdbImage(work.poster_path, 'w185')"
          :alt="workTitle(work)"
          :kind="work.media_type"
          referrer-policy="no-referrer"
        />
        <div>
          <h3 class="nsd-picked-title">{{ workTitle(work) }}</h3>
          <p class="nsd-muted">
            {{ [workYear(work), isTv ? '剧集' : '电影'].filter(Boolean).join(' · ') }}
          </p>
        </div>
      </header>

      <div v-if="step === 2" class="nsd-range">
        <LoadingCard v-if="seasonsLoading" message="正在读季列表…" />
        <p v-else-if="seasonsError" class="nsd-error" role="alert">
          季列表没读到（{{
            describeMediaError(seasonsError).message
          }}）。可以重试，或者直接订全部季。
          <button type="button" class="m-btn m-btn-sm m-btn-ghost" @click="loadSeasons(work.id)">
            重试
          </button>
        </p>
        <SeasonEpisodePicker
          v-else
          :seasons="seasons"
          :model-value="selection"
          @update:model-value="selection = $event"
        />
      </div>

      <div v-else class="nsd-how">
        <LoadingCard v-if="contextLoading && !draft" message="正在读默认设置…" />
        <ErrorCard
          v-else-if="contextError && !draft"
          title="默认设置没读到"
          :message="describeMediaError(contextError).message"
          :retry="() => void loadContext()"
        />
        <template v-else-if="draft && defaults">
          <SubscriptionForm
            v-model="draft"
            :media-type="work.media_type"
            :title="workTitle(work)"
            :defaults="defaults.policy"
            :sources="sources"
            :accounts="accounts"
            :profiles="profiles"
            :extensions="extensions"
            :errors="errors"
            :disabled="submitting"
          />
          <section class="nsd-start">
            <label class="nsd-switch">
              <input
                v-model="active"
                type="checkbox"
                role="switch"
                class="m-switch"
                data-field="active"
                :disabled="submitting"
              />
              建好就启用
            </label>
            <label class="nsd-switch">
              <input
                v-model="runNow"
                type="checkbox"
                role="switch"
                class="m-switch"
                data-field="run_immediately"
                :disabled="submitting || !active"
              />
              建好立即运行一次
            </label>
          </section>
        </template>
      </div>

      <div v-if="submitError" class="nsd-submit-error" data-test="submit-error" role="alert">
        <b>{{ submitError.title }}</b>
        <span>{{ submitError.message }}</span>
        <p v-if="submitError.existingId" data-test="existing">
          <RouterLink :to="`/admin/subscriptions/${encodeURIComponent(submitError.existingId)}`"
            >打开已有的订阅</RouterLink
          >
        </p>
      </div>
    </template>

    <template #footer>
      <div class="nsd-footer">
        <!-- 第一步点作品卡片就往下走，没有按钮：写一句该怎么做，不留一条空栏 -->
        <span v-if="step === 1" class="nsd-hint" data-test="step-hint">点一部作品继续</span>
        <button
          v-if="step > 1"
          type="button"
          class="m-btn m-btn-ghost"
          data-test="back"
          :disabled="submitting"
          @click="back"
        >
          上一步
        </button>
        <span class="nsd-spacer" />
        <button
          v-if="step === 2"
          type="button"
          class="m-btn m-btn-primary"
          data-test="next"
          :disabled="seasonsLoading"
          @click="step = 3"
        >
          下一步
        </button>
        <button
          v-if="step === 3"
          type="button"
          class="m-btn m-btn-primary"
          data-test="submit"
          :disabled="submitting || !draft"
          @click="submit"
        >
          {{ submitting ? '正在创建…' : '创建订阅' }}
        </button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
.nsd-steps {
  display: flex;
  gap: 6px;
  margin: 0 0 16px;
  padding: 0;
  list-style: none;
  counter-reset: step;
}
.nsd-steps li {
  counter-increment: step;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 12px 4px 6px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
.nsd-steps li::before {
  content: counter(step);
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
  background: var(--m-fill-3);
}
.nsd-steps li.is-current {
  color: var(--m-text);
  border-color: color-mix(in srgb, var(--accent) 50%, var(--m-line));
}
.nsd-steps li.is-current::before {
  color: var(--text-on-accent);
  background: linear-gradient(135deg, var(--accent-2), var(--accent));
}
.nsd-steps li.is-done {
  color: var(--m-text-2);
}
.nsd-find,
.nsd-range,
.nsd-how {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.nsd-search {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.nsd-query {
  flex: 1;
  min-width: 180px;
}
.nsd-year {
  width: 84px;
}
.nsd-works {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 10px;
}
.nsd-work {
  width: 100%;
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 12px;
  padding: 10px;
  font: inherit;
  color: inherit;
  text-align: left;
}
.nsd-work-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.nsd-work-title {
  font-weight: 600;
  color: var(--m-text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.nsd-work-meta {
  display: flex;
  gap: 8px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.nsd-work-overview {
  font-size: var(--fs-xs);
  line-height: 1.5;
  color: var(--m-text-2);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.nsd-more {
  align-self: center;
}
.nsd-picked {
  display: grid;
  grid-template-columns: 56px minmax(0, 1fr);
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.nsd-picked-title {
  margin: 0;
  font-size: var(--fs-lg, 17px);
  font-weight: 600;
  color: var(--m-text);
}
.nsd-muted {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.nsd-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.nsd-start {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 24px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
.nsd-switch {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.nsd-submit-error {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  background: color-mix(in srgb, var(--state-error) 9%, var(--m-fill-1));
  border: 1px solid color-mix(in srgb, var(--state-error) 35%, var(--m-line));
}
.nsd-submit-error b {
  color: var(--m-text);
}
.nsd-submit-error p {
  margin: 4px 0 0;
}
.nsd-submit-error a {
  color: var(--accent);
}
.nsd-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}
.nsd-spacer {
  flex: 1;
}
.nsd-hint {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
@media (max-width: 768px) {
  .nsd-works {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
