<script setup lang="ts">
// features/subscriptions/components/EditSubscription.vue —— 订阅详情的「编辑」（设计 6.2）
// 表单同新建的第 3 步（SubscriptionForm），剧集上面多一块选季集（SeasonEpisodePicker）。只发改了的部分（patchBody），
// 按读进来时的版本发：别处先改了就回 409，store 已经重读，这里列出别处改了哪些分区，
// 由用户选「放弃我的修改」或「按新版本保存我的修改」（只发自己改的部分）。
// 别处改了、自己还没动过：直接换成新的。有没保存的修改时往外报 dirty，离开页面要不要确认由页面决定。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import ErrorCard from '@/components/ErrorCard.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { AbortError, ApiError } from '@/api/errors'
import { useMediaDirectoriesApi } from '@/api/media/directories'
import { describeMediaError } from '@/api/media/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { useToast } from '@/composables/useToast'
import RevisionConflict from '@/features/media/components/RevisionConflict.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type {
  CatalogSeasonSummary,
  CloudAccountView,
  StrmProfileView,
  SubscriptionDefaultsView,
  SubscriptionPatch,
  SubscriptionView,
} from '@/types/media'
import { useSubscriptionsApi } from '../api'
import { readSelection, type Selection } from '../selection'
import { useSubscriptionsStore } from '../store'
import {
  changedSections,
  draftFromSubscription,
  patchBody,
  serverErrors,
  sourceOptions,
  validateDraft,
  type DraftErrors,
  type FormDraft,
} from '../subscriptionForm'
import SeasonEpisodePicker from './SeasonEpisodePicker.vue'
import SubscriptionForm from './SubscriptionForm.vue'

type Changes = Omit<SubscriptionPatch, 'expected_revision'>

const props = defineProps<{ sub: SubscriptionView; readOnly: boolean }>()
const emit = defineEmits<{ dirty: [dirty: boolean] }>()

const api = useSubscriptionsApi()
const dirs = useMediaDirectoriesApi()
const store = useSubscriptionsStore()
const caps = useMediaCapabilities()
const toast = useToast()

const isTv = computed(() => props.sub.media_type === 'tv')
const sources = computed(() => sourceOptions(caps.data?.search_sources))

// ---- 读默认值、账号、STRM 配置、后缀和季列表 ----
const defaults = ref<SubscriptionDefaultsView | null>(null)
const accounts = ref<CloudAccountView[]>([])
const profiles = ref<StrmProfileView[]>([])
const extensions = ref<string[]>([])
const ctxError = ref<unknown>(null)
const seasons = ref<CatalogSeasonSummary[]>([])
const seasonsLoaded = ref(false)
const seasonsError = ref<unknown>(null)
let controller: AbortController | null = null

async function loadContext(): Promise<void> {
  controller?.abort('superseded')
  const mine = new AbortController()
  controller = mine
  ctxError.value = null
  try {
    const [d, a, p, e] = await Promise.all([
      api.defaults(mine.signal),
      dirs.cloudAccounts(mine.signal),
      api.strmProfiles({ limit: 200 }, mine.signal),
      api.videoExtensions(mine.signal),
    ])
    if (controller !== mine) return
    defaults.value = d
    accounts.value = a
    profiles.value = p.items
    extensions.value = e
    rebase(props.sub)
  } catch (err) {
    if (controller === mine && !(err instanceof AbortError)) ctxError.value = err
  }
}

async function loadSeasons(): Promise<void> {
  if (!isTv.value) return
  seasonsError.value = null
  try {
    const title = await api.catalogTitle('tv', props.sub.tmdb_id, new AbortController().signal)
    seasons.value = title.seasons ?? []
    seasonsLoaded.value = true
  } catch (err) {
    if (!(err instanceof AbortError)) seasonsError.value = err
  }
}

void loadContext()
void loadSeasons()

// ---- 草稿和它读进来时的样子 ----
const base = ref<{ draft: FormDraft; selection: Selection; revision: number } | null>(null)
const draft = ref<FormDraft | null>(null)
const selection = ref<Selection | null>(null)
const errors = ref<DraftErrors>({})
const conflict = ref<string[] | null>(null)
const saveError = ref<{ title: string; message: string; existingId: string | null } | null>(null)
const saving = ref(false)

function selectionOf(sub: SubscriptionView): Selection {
  // 订阅来自 store，是响应式代理：JSON 复制一份再读
  return readSelection(JSON.parse(JSON.stringify(sub.selection ?? null)))
}

function rebase(sub: SubscriptionView): void {
  if (!defaults.value) return
  const ctx = { defaults: defaults.value, sources: sources.value }
  base.value = {
    draft: draftFromSubscription(sub, ctx),
    selection: selectionOf(sub),
    revision: sub.revision,
  }
  draft.value = draftFromSubscription(sub, ctx)
  selection.value = selectionOf(sub)
  errors.value = {}
  conflict.value = null
  saveError.value = null
}

function changesFrom(from: { draft: FormDraft; selection: Selection }): Changes | null {
  if (!draft.value || !selection.value) return null
  return patchBody(
    draft.value,
    from.draft,
    isTv.value ? { selection: selection.value, baseSelection: from.selection } : undefined,
  )
}

const dirty = computed(() => (base.value ? changesFrom(base.value) !== null : false))
watch(dirty, (value) => emit('dirty', value))

// 别处改了（版本变了）、自己还没动过：直接换成新的；动过就留着，保存时再比
watch(
  () => props.sub.revision,
  () => {
    if (!dirty.value && !saving.value) rebase(props.sub)
  },
)

// ---- 保存 ----
function latest(): SubscriptionView {
  return store.find(props.sub.subscription_id) ?? props.sub
}

function showConflict(): void {
  if (!defaults.value || !base.value) return
  const server = latest()
  const ctx = { defaults: defaults.value, sources: sources.value }
  const serverChanges = patchBody(
    draftFromSubscription(server, ctx),
    base.value.draft,
    isTv.value
      ? { selection: selectionOf(server), baseSelection: base.value.selection }
      : undefined,
  )
  conflict.value = changedSections(serverChanges)
}

/** against 不传：按读进来时的版本发（别处先改了会回 409）；冲突后「按新版本保存」传最新的订阅 */
async function save(against?: SubscriptionView): Promise<void> {
  if (!draft.value || !base.value || saving.value || props.readOnly) return
  const found = validateDraft(draft.value, profiles.value)
  errors.value = found
  if (Object.keys(found).length > 0) {
    saveError.value = {
      title: '还有几处要改',
      message: Object.values(found).join('；'),
      existingId: null,
    }
    return
  }
  const body = changesFrom(base.value)
  if (!body) return
  const target = against ?? { ...props.sub, revision: base.value.revision }
  saving.value = true
  saveError.value = null
  try {
    const updated = await store.patch(target, body)
    rebase(updated)
    toast.success('已保存')
  } catch (err) {
    if (err instanceof AbortError) return
    if (err instanceof WriteOutcomeUnknownError) {
      toast.warn('保存：没收到结果，请核对后再试')
    } else if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
      showConflict()
    } else {
      const view = describeMediaError(err)
      if (view.code === 'VALIDATION_ERROR') errors.value = serverErrors(view.fields)
      saveError.value = { title: view.title, message: view.message, existingId: view.existingId }
    }
  } finally {
    saving.value = false
  }
}

function discard(): void {
  rebase(latest())
}
function overwrite(): void {
  void save(latest())
}

// ---- 结果未知 ----
const pendingIntent = computed(() => {
  const intent = store.intentFor('patch', props.sub.subscription_id)
  return intent?.state === 'unknown' ? intent : null
})
function dismissPending(): void {
  store.dismissIntent('patch', props.sub.subscription_id)
}

onBeforeUnmount(() => {
  controller?.abort('closed')
  if (dirty.value) emit('dirty', false)
})
</script>

<template>
  <div class="es">
    <ErrorCard
      v-if="!draft && ctxError"
      title="订阅设置没读到"
      :message="describeMediaError(ctxError).message"
      :retry="() => void loadContext()"
    />
    <LoadingCard v-else-if="!draft || !defaults" message="正在读订阅设置…" />
    <template v-else>
      <UnknownOutcome
        v-if="pendingIntent"
        :description="pendingIntent.description"
        can-resend
        :busy="saving"
        @resend="save()"
        @dismiss="dismissPending"
      />
      <RevisionConflict
        v-if="conflict"
        :fields="conflict"
        :busy="saving"
        @reload="discard"
        @overwrite="overwrite"
      />
      <div v-if="saveError" class="es-error" role="alert">
        <strong>{{ saveError.title }}</strong>
        <span>{{ saveError.message }}</span>
        <RouterLink v-if="saveError.existingId" :to="`/admin/subscriptions/${saveError.existingId}`"
          >打开已有的订阅</RouterLink
        >
      </div>

      <section
        v-if="isTv"
        class="es-section"
        data-section="selection"
        :class="{ 'is-invalid': errors.selection }"
      >
        <h3 class="es-title">选集</h3>
        <p v-if="seasonsError" class="es-muted" data-test="seasons-error">
          TMDB 的季列表没读到，选集暂时改不了。
          <button type="button" class="m-btn m-btn-sm m-btn-ghost" @click="loadSeasons()">
            重试
          </button>
        </p>
        <SeasonEpisodePicker
          v-else-if="seasonsLoaded && selection"
          :seasons="seasons"
          :model-value="selection"
          :disabled="readOnly || saving"
          @update:model-value="selection = $event"
        />
        <p v-else class="es-muted">正在读季列表…</p>
        <p v-if="errors.selection" class="es-field-error" role="alert">{{ errors.selection }}</p>
      </section>

      <SubscriptionForm
        v-model="draft"
        :media-type="sub.media_type"
        :title="sub.title"
        :defaults="defaults.policy"
        :sources="sources"
        :accounts="accounts"
        :profiles="profiles"
        :extensions="extensions"
        :errors="errors"
        :next-run-at="sub.next_run_at"
        :disabled="readOnly || saving"
      />

      <footer class="es-actions">
        <span v-if="dirty" class="es-dirty">有没保存的修改</span>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-glass"
          data-action="discard"
          :disabled="!dirty || saving"
          @click="rebase(sub)"
        >
          撤销修改
        </button>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-primary"
          data-action="save"
          :disabled="readOnly || !dirty || saving"
          @click="save()"
        >
          {{ saving ? '正在保存…' : '保存' }}
        </button>
      </footer>
    </template>
  </div>
</template>

<style scoped>
.es {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.es-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.es-title {
  margin: 0;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-2);
}
.es-muted {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.es-field-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.es-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  padding: 10px 14px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--state-error) 36%, transparent);
  background: color-mix(in srgb, var(--state-error) 7%, transparent);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.es-error strong {
  color: var(--state-error);
}
.es-error a {
  color: var(--accent);
}
/* 吸底保存条浮在表单上面：用玻璃底（同任务设置、热榜默认设置的保存条），免得文字和后面的行叠在一起。
   --m-card-bg 本身是渐变，不能再当渐变的色标用（整条 background 会作废） */
.es-actions {
  position: sticky;
  bottom: 12px;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 10px 12px 10px 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--m-line-2);
  background: var(--m-glass-bar);
  backdrop-filter: blur(18px) saturate(1.4);
  -webkit-backdrop-filter: blur(18px) saturate(1.4);
  box-shadow: var(--m-card-shadow-hover);
}
.es-dirty {
  margin-right: auto;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
</style>
