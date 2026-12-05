<script setup lang="ts">
// features/subscriptions/components/RefetchDialog.vue —— 订阅的「重找」（设计 6.2）
// POST /subscriptions/{id}/refetch：重新找一遍、换掉已有的文件，新文件核验成功后才清理旧版本。
// 剧集选全部选集或指定季集（每季整季或集号，范围不能超出订阅的选集，后端会再查）；电影不选范围。
// 有一轮在跑时后端回 409 JOB_ALREADY_ACTIVE；结果未知时用同一个请求再试（store 记着意图）。
import { computed, ref, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import { AbortError, ApiError } from '@/api/errors'
import { describeMediaError } from '@/api/media/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import type { ReceiptView, RefetchScope, SubscriptionView } from '@/types/media'
import { seasonName } from '../episodeMatrix'
import { parseEpisodeList } from '../selection'
import { useSubscriptionsStore } from '../store'
import { subscriptionTitle } from '../subscriptionView'

const props = defineProps<{
  open: boolean
  sub: SubscriptionView
  /** 可以重找的季：订阅选了的季（全部季时取季集记录和 TMDB 季列表里有的） */
  seasons: number[]
}>()
const emit = defineEmits<{ close: []; done: [receipt: ReceiptView]; openJob: [jobId: string] }>()
const store = useSubscriptionsStore()

const isTv = computed(() => props.sub.media_type === 'tv')
const mode = ref<'all' | 'pick'>('all')
const picks = ref<Record<number, { on: boolean; text: string }>>({})
const busy = ref(false)
const error = ref<unknown>(null)

watch(
  () => props.open,
  (open) => {
    if (!open) return
    mode.value = 'all'
    picks.value = Object.fromEntries(props.seasons.map((s) => [s, { on: false, text: '' }]))
    error.value = null
  },
  { immediate: true },
)

type Episodes = RefetchScope['episodes'][string]

/** 空着（或只有分隔符）是整季 */
function episodesOf(text: string): Episodes | 'invalid' {
  const parsed = parseEpisodeList(text)
  if (parsed === 'invalid') return 'invalid'
  return parsed.length === 0 ? 'all' : parsed
}

const scope = computed<{ value: RefetchScope | null; problem: string | null }>(() => {
  if (!isTv.value) return { value: null, problem: null }
  if (mode.value === 'all') {
    if (props.seasons.length === 0) {
      return {
        value: null,
        problem: '还不知道有哪几季：等订阅跑过一轮，或者 TMDB 季列表读到以后再试',
      }
    }
    return {
      value: {
        seasons: [...props.seasons],
        episodes: Object.fromEntries(props.seasons.map((s) => [String(s), 'all' as const])),
      },
      problem: null,
    }
  }
  const chosen = props.seasons.filter((s) => picks.value[s]?.on)
  if (chosen.length === 0) return { value: null, problem: '至少选一季' }
  const episodes: RefetchScope['episodes'] = {}
  for (const season of chosen) {
    const value = episodesOf(picks.value[season]?.text ?? '')
    if (value === 'invalid') return { value: null, problem: '有一季的集号写法不对' }
    episodes[String(season)] = value
  }
  return { value: { seasons: chosen, episodes }, problem: null }
})

const canSubmit = computed(() => !busy.value && scope.value.problem === null)

function invalidText(season: number): boolean {
  const pick = picks.value[season]
  return Boolean(pick?.on) && episodesOf(pick?.text ?? '') === 'invalid'
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === 'JOB_ALREADY_ACTIVE') return '有一轮正在跑，等它跑完再重找'
    if (err.code === 'REVISION_CONFLICT') return '订阅刚被别处改过，已经刷新，请再点一次'
    if (err.code === 'INVALID_STATE') return '订阅已归档，不能重找'
  }
  return describeMediaError(err).message
}
const activeJob = computed(
  () =>
    error.value instanceof ApiError &&
    error.value.code === 'JOB_ALREADY_ACTIVE' &&
    props.sub.latest_job_id,
)

async function submit(): Promise<void> {
  if (!canSubmit.value) return
  busy.value = true
  error.value = null
  try {
    emit('done', await store.refind(props.sub, scope.value.value))
  } catch (err) {
    if (!(err instanceof AbortError) && !(err instanceof WriteOutcomeUnknownError)) {
      error.value = err
    }
  } finally {
    busy.value = false
  }
}

const pendingIntent = computed(() => {
  const intent = store.intentFor('refetch', props.sub.subscription_id)
  return intent?.state === 'unknown' ? intent : null
})
</script>

<template>
  <Modal :open="open" :title="`重找：${subscriptionTitle(sub)}`" size="md" @close="emit('close')">
    <div class="rf">
      <p class="rf-note">
        重新找一遍、换掉已有的文件。新文件核验成功后才清理旧版本，找不到更合适的就不动现在的。
      </p>

      <template v-if="isTv">
        <div class="m-seg is-sm" role="radiogroup" aria-label="重找范围">
          <button
            type="button"
            role="radio"
            data-mode="all"
            :class="{ 'is-active': mode === 'all' }"
            :aria-checked="mode === 'all'"
            @click="mode = 'all'"
          >
            全部选集
          </button>
          <button
            type="button"
            role="radio"
            data-mode="pick"
            :class="{ 'is-active': mode === 'pick' }"
            :aria-checked="mode === 'pick'"
            @click="mode = 'pick'"
          >
            指定季集
          </button>
        </div>
        <ul v-if="mode === 'pick'" class="rf-seasons">
          <li v-for="season in seasons" :key="season" class="rf-season" :data-season="season">
            <label class="rf-check">
              <input v-model="picks[season].on" type="checkbox" />
              {{ seasonName(season) }}
            </label>
            <input
              v-model="picks[season].text"
              type="text"
              class="m-input rf-episodes"
              placeholder="集号，例如 1-3, 5；空着是整季"
              :aria-label="`${seasonName(season)}的集号`"
              :disabled="!picks[season].on"
            />
            <span v-if="invalidText(season)" class="rf-invalid">集号写法不对</span>
          </li>
        </ul>
        <p v-if="scope.problem" class="rf-muted">{{ scope.problem }}</p>
      </template>

      <UnknownOutcome
        v-if="pendingIntent"
        :description="pendingIntent.description"
        can-resend
        :busy="busy"
        @resend="submit()"
        @dismiss="store.dismissIntent('refetch', sub.subscription_id)"
      />
      <p v-if="error" class="rf-error" role="alert">
        {{ errorText(error) }}
        <button
          v-if="activeJob"
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-action="open-latest"
          @click="emit('openJob', String(sub.latest_job_id))"
        >
          查看这一轮
        </button>
      </p>
    </div>
    <template #footer>
      <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="emit('close')">取消</button>
      <button
        type="button"
        class="m-btn m-btn-sm m-btn-primary"
        data-action="confirm-refetch"
        :disabled="!canSubmit"
        @click="submit()"
      >
        {{ busy ? '正在提交…' : '开始重找' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.rf {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.rf-note,
.rf-muted {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.rf-note {
  color: var(--m-text-2);
}
.rf-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.rf-seasons {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.rf-season {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr);
  gap: 4px 10px;
  align-items: center;
}
.rf-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.rf-episodes {
  min-width: 0;
}
.rf-invalid {
  grid-column: 2;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
</style>
