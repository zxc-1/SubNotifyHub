<script setup lang="ts">
// features/subscriptions/components/SearchPreview.vue —— 订阅详情的「搜索预览」（设计 6.2）
// 发起搜索（POST /subscriptions/{id}/search）由页面做：顶部动作和这里的按钮都交给页面，任务 ID 放在地址里（?search=）。
// 摘要 /search-results/{job_id} 没跑完也能读：没跑完每 3 秒重读一次，订阅类任务结束（reloadKey 变了）立刻重读。
// 候选要等任务到终态才冻结，之前回 409 SEARCH_RESULT_NOT_READY，就接着等。
// 只读展示：决定、原因和评分分量都是后端给的，前端不自己算分；预览不转存、不解锁。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { describeMediaError } from '@/api/media/errors'
import { useCursorList } from '@/api/media/pagination'
import Icon from '@/components/Icon.vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import { until } from '@/features/tasks/taskView'
import type { SearchCandidate, SearchSummary, SubscriptionView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { useSubscriptionsApi, type CandidatesQuery } from '../api'
import {
  candidateView,
  decisionCounts,
  sourceOutcomeView,
  summaryHeadline,
  summaryNotes,
} from '../searchView'
import { searchSourceLabel } from '../subscriptionView'

const POLL_MS = 3_000
const PAGE = 50

type Decision = SearchCandidate['decision'] | 'all'

const props = defineProps<{
  sub: SubscriptionView
  jobId: string | null
  reloadKey: number
  readOnly: boolean
  starting: boolean
  now: number
}>()
const emit = defineEmits<{ start: []; openJob: [jobId: string] }>()
const api = useSubscriptionsApi()

const canStart = computed(
  () => !props.readOnly && !props.starting && props.sub.lifecycle !== 'archived',
)

const summary = ref<SearchSummary | null>(null)
const notFound = ref(false)
const loadError = ref<unknown>(null)
const decision = ref<Decision>('all')

let summaryController: AbortController | null = null
let timer: ReturnType<typeof setTimeout> | null = null
/** 候选已经读过的任务；换任务、换筛选或候选还没冻结时清空 */
let candidatesFor: string | null = null

function clearTimer(): void {
  if (timer !== null) clearTimeout(timer)
  timer = null
}
function schedule(jobId: string): void {
  clearTimer()
  timer = setTimeout(() => void loadSummary(jobId), POLL_MS)
}

const list = useCursorList<SearchCandidate, { jobId: string; decision: Decision }>(
  (params, cursor, signal) => {
    const query: CandidatesQuery =
      params.decision === 'all'
        ? { limit: PAGE, cursor }
        : { decision: params.decision, limit: PAGE, cursor }
    return api.candidates(params.jobId, query, signal)
  },
  { jobId: '', decision: 'all' },
)
const notReady = computed(() => {
  const err = list.error.value
  return err instanceof ApiError && err.code === 'SEARCH_RESULT_NOT_READY'
})

async function loadCandidates(jobId: string): Promise<void> {
  candidatesFor = jobId
  await list.reset({ jobId, decision: decision.value })
  if (props.jobId !== jobId || !notReady.value) return
  candidatesFor = null
  schedule(jobId)
}

async function loadSummary(jobId: string): Promise<void> {
  clearTimer()
  summaryController?.abort('superseded')
  const mine = new AbortController()
  summaryController = mine
  try {
    const next = await api.searchSummary(jobId, mine.signal)
    if (summaryController !== mine) return
    summary.value = next
    notFound.value = false
    loadError.value = null
    if (!next.complete) schedule(jobId)
    else if (candidatesFor !== jobId) void loadCandidates(jobId)
  } catch (err) {
    if (summaryController !== mine || err instanceof AbortError) return
    if (err instanceof ApiError && err.status === 404) notFound.value = true
    else loadError.value = err
  } finally {
    if (summaryController === mine) summaryController = null
  }
}

watch(
  () => props.jobId,
  (jobId) => {
    clearTimer()
    summaryController?.abort('superseded')
    summary.value = null
    notFound.value = false
    loadError.value = null
    candidatesFor = null
    decision.value = 'all'
    list.replace(() => [])
    if (jobId) void loadSummary(jobId)
  },
  { immediate: true },
)
watch(
  () => props.reloadKey,
  () => {
    if (props.jobId) void loadSummary(props.jobId)
  },
)
onBeforeUnmount(() => {
  clearTimer()
  summaryController?.abort('closed')
})

function pick(next: Decision): void {
  if (decision.value === next || !props.jobId) return
  decision.value = next
  void loadCandidates(props.jobId)
}

const headline = computed(() => (summary.value ? summaryHeadline(summary.value) : null))
const notes = computed(() => (summary.value ? summaryNotes(summary.value) : []))
const outcomes = computed(() => (summary.value?.source_outcomes ?? []).map(sourceOutcomeView))
const effective = computed(() => (summary.value?.effective_sources ?? []).map(searchSourceLabel))
const filters = computed(() => {
  if (!summary.value) return []
  const total = summary.value.counts?.candidates
  return [
    { decision: 'all' as const, label: '全部', count: typeof total === 'number' ? total : null },
    ...decisionCounts(summary.value),
  ]
})
const candidates = computed(() =>
  list.items.value.map((c) => ({ id: c.candidate_id, view: candidateView(c) })),
)

function retryText(at: string | null): string | null {
  const ts = Date.parse(at ?? '')
  return Number.isFinite(ts) ? `${until(ts, props.now)}可以再试` : null
}
</script>

<template>
  <div class="sp">
    <template v-if="!jobId">
      <p class="sp-intro" data-test="search-intro">
        按这个订阅现在的设置搜一遍、挑一遍，看看能找到什么。只搜不转存，也不解锁付费资源；结果保留一段时间。
      </p>
      <div>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-primary"
          data-action="start-search"
          :disabled="!canStart"
          @click="emit('start')"
        >
          <Icon name="search" :size="14" />{{ starting ? '正在发起…' : '开始搜索预览' }}
        </button>
      </div>
    </template>

    <template v-else>
      <header class="sp-head">
        <span
          v-if="headline"
          class="sp-headline"
          :class="`is-${headline.tone}`"
          data-test="headline"
          >{{ headline.label }}</span
        >
        <JobStatus v-if="summary && !summary.complete" :state="summary.job_state" />
        <span v-if="summary?.expires_at" class="sp-muted"
          >结果保留到 {{ formatDateTime(summary.expires_at) }}</span
        >
        <span class="sp-spacer" />
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-action="open-job"
          @click="emit('openJob', jobId)"
        >
          任务详情
        </button>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-glass"
          data-action="start-search"
          :disabled="!canStart"
          @click="emit('start')"
        >
          {{ starting ? '正在发起…' : '重新搜索' }}
        </button>
      </header>

      <p v-if="notFound" class="sp-muted" data-test="not-found">
        这次预览的结果找不到了：多半已经过期，重新搜索一次就好。
      </p>
      <p v-else-if="loadError" class="sp-error" role="alert">
        搜索结果没读到：{{ describeMediaError(loadError).message }}
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          @click="jobId && loadSummary(jobId)"
        >
          重试
        </button>
      </p>
      <p v-else-if="!summary" class="sp-muted">正在读搜索结果…</p>

      <template v-if="summary">
        <p v-if="effective.length > 0" class="sp-muted" data-test="effective">
          用到的来源：{{ effective.join('、') }}
        </p>
        <ul v-if="notes.length > 0" class="sp-notes">
          <li v-for="note in notes" :key="note">{{ note }}</li>
        </ul>

        <section v-if="outcomes.length > 0" class="sp-section" aria-label="各来源的结果">
          <h3 class="sp-title">各来源</h3>
          <ul class="sp-outcomes">
            <li
              v-for="(o, index) in outcomes"
              :key="`${summary.source_outcomes[index]?.source_id}-${index}`"
              class="sp-outcome"
              :data-outcome="summary.source_outcomes[index]?.source_id"
            >
              <b>{{ o.source }}</b>
              <span class="sp-badge" :class="`is-${o.status.tone}`">{{ o.status.label }}</span>
              <span class="m-num">{{ o.hits }} 个结果</span>
              <span v-if="o.reason" class="sp-reason">{{ o.reason }}</span>
              <span v-for="note in o.notes" :key="note" class="sp-muted">{{ note }}</span>
              <span v-if="retryText(o.retryAt)" class="sp-muted">{{ retryText(o.retryAt) }}</span>
              <a
                v-if="o.entryUrl"
                class="sp-link"
                data-test="entry"
                :href="o.entryUrl"
                target="_blank"
                rel="noopener noreferrer"
                >去处理<Icon name="external" :size="12"
              /></a>
            </li>
          </ul>
        </section>

        <section v-if="summary.complete" class="sp-section" aria-label="候选">
          <h3 class="sp-title">候选</h3>
          <nav class="m-seg is-sm sp-filters" aria-label="按决定筛选">
            <button
              v-for="f in filters"
              :key="f.decision"
              type="button"
              :data-decision="f.decision"
              :class="{ 'is-active': decision === f.decision }"
              :aria-pressed="decision === f.decision"
              @click="pick(f.decision)"
            >
              {{ f.label }}<span v-if="f.count !== null" class="m-num sp-count">{{ f.count }}</span>
            </button>
          </nav>
          <p v-if="notReady" class="sp-muted" data-test="candidates-waiting">候选还在整理，稍等…</p>
          <p v-else-if="list.error.value" class="sp-error" role="alert">
            候选没读到：{{ describeMediaError(list.error.value).message }}
            <button type="button" class="m-btn m-btn-sm m-btn-ghost" @click="list.retry()">
              重试
            </button>
          </p>
          <p
            v-else-if="list.loaded.value && candidates.length === 0"
            class="sp-muted"
            data-test="candidates-empty"
          >
            没有候选。
          </p>
          <ul v-if="candidates.length > 0" class="sp-candidates">
            <li v-for="c in candidates" :key="c.id" class="sp-candidate" :data-candidate="c.id">
              <div class="sp-cand-head">
                <span class="sp-badge" :class="`is-${c.view.decision.tone}`">{{
                  c.view.decision.label
                }}</span>
                <span v-if="c.view.reason" class="sp-reason">{{ c.view.reason }}</span>
              </div>
              <div class="sp-cand-title">
                <b>{{ c.view.title }}</b>
                <span v-if="c.view.year" class="sp-muted">{{ c.view.year }}</span>
                <span v-if="c.view.episodes" class="m-num">{{ c.view.episodes }}</span>
              </div>
              <div class="sp-cand-meta">
                <span v-for="tag in c.view.quality" :key="tag" class="sp-tag">{{ tag }}</span>
                <span>{{ c.view.kind }}</span>
                <span v-if="c.view.mode">{{ c.view.mode }}</span>
                <span v-if="c.view.access" class="sp-warn">{{ c.view.access }}</span>
                <span v-if="c.view.verification">{{ c.view.verification }}</span>
                <span v-if="c.view.source" class="sp-muted">来自 {{ c.view.source }}</span>
              </div>
              <div v-if="c.view.rank.length > 0" class="sp-rank" aria-label="评分分量">
                <span v-for="r in c.view.rank" :key="r.key" class="m-num"
                  >{{ r.label }} {{ r.value }}</span
                >
              </div>
              <p v-if="c.view.qualityReasons.length > 0" class="sp-muted">
                质量：{{ c.view.qualityReasons.join('、') }}
              </p>
            </li>
          </ul>
          <LoadMore
            v-if="candidates.length > 0"
            :has-more="list.hasMore.value"
            :loading="list.loading.value"
            :loaded="candidates.length"
            :total="list.total.value"
            @more="list.loadMore()"
          />
        </section>
      </template>
    </template>
  </div>
</template>

<style scoped>
.sp {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.sp-intro,
.sp-muted {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.sp-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.sp-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}
.sp-spacer {
  flex: 1;
}
.sp-headline {
  font-size: var(--fs-base);
  font-weight: 700;
  color: var(--m-text);
}
.sp-headline.is-success {
  color: var(--state-success);
}
.sp-headline.is-warning {
  color: var(--state-warning);
}
.sp-headline.is-danger {
  color: var(--state-error);
}
.sp-notes {
  margin: 0;
  padding-left: 18px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sp-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sp-title {
  margin: 4px 0 0;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-2);
}
.sp-outcomes,
.sp-candidates {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.sp-outcome {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sp-outcome b {
  color: var(--m-text);
}
.sp-reason {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sp-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: var(--fs-sm);
  color: var(--accent);
  text-decoration: none;
}
.sp-badge,
.sp-tag {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--m-text-2);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
}
.sp-tag {
  font-weight: 500;
}
.sp-badge.is-success {
  color: var(--state-success);
}
.sp-badge.is-warning {
  color: var(--state-warning);
}
.sp-badge.is-danger {
  color: var(--state-error);
}
.sp-badge.is-info {
  color: var(--m-text);
}
.sp-filters {
  align-self: flex-start;
  /* 放不下时在栏里横向滑，文字不折行（390 宽下曾挤成「全/部」「待确/认」） */
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}
.sp-filters::-webkit-scrollbar {
  display: none;
}
.sp-filters > button {
  flex-shrink: 0;
  white-space: nowrap;
}
@media (max-width: 768px) {
  /* 390 宽下五个筛选一行放下 */
  .sp-filters.m-seg.m-seg.is-sm > button {
    padding: 0 9px;
  }
}
.sp-count {
  margin-left: 6px;
  color: var(--m-text-3);
}
.sp-candidate {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
}
.sp-cand-head,
.sp-cand-title,
.sp-cand-meta,
.sp-rank {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  min-width: 0;
}
.sp-cand-title b {
  font-size: var(--fs-sm);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.sp-cand-meta,
.sp-rank {
  font-size: var(--fs-xs);
  color: var(--m-text-2);
}
.sp-rank {
  color: var(--m-text-3);
}
.sp-warn {
  color: var(--state-warning);
}
</style>
