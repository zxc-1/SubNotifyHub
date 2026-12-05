<script setup lang="ts">
// features/subscriptions/components/ArchiveDialog.vue —— 订阅的「归档」和归档后的清理（设计 6.2）
// 后端事实（subscription_lifecycle.py、subscriptions.py 的 _archive_cleanup_in）：
// - 归档（DELETE）时按订阅默认设置的 cleanup 自动排清理，不经过预览；默认是网盘文件和 STRM 都留着。
//   默认设置会删的时候要写明，能先列出要删的看看（预览只用来看，归档后版本变了，不能拿来确认）。
// - 另外想删的：归档后按新版本 POST cleanup/previews 列出每个账号要删的网盘文件和 STRM，确认了才 cleanup/confirm；
//   预览 15 分钟内有效，过期回 409 PLAN_STALE，要重新列。已归档的订阅只做这一步。
// - 有一轮在跑时归档回 409 JOB_ALREADY_ACTIVE，要先取消或者等它跑完。
import { computed, reactive, ref, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import { AbortError, ApiError } from '@/api/errors'
import { providerLabel } from '@/api/media/directories'
import { describeMediaError } from '@/api/media/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type {
  CleanupPreview,
  ReceiptView,
  SubscriptionDefaultsView,
  SubscriptionView,
} from '@/types/media'
import { formatBytes, formatDateTime } from '@/utils/format'
import { useSubscriptionsApi } from '../api'
import { archiveDefaults, groupCleanup } from '../cleanupView'
import { useSubscriptionsStore } from '../store'
import { liveRun, subscriptionTitle } from '../subscriptionView'

type Flags = { cloud: boolean; strm: boolean }

const props = defineProps<{ open: boolean; sub: SubscriptionView }>()
const emit = defineEmits<{
  close: []
  archived: [sub: SubscriptionView]
  cleaned: [receipt: ReceiptView]
  openJob: [jobId: string]
}>()

const api = useSubscriptionsApi()
const store = useSubscriptionsStore()
const caps = useMediaCapabilities()

/** 打开时就已归档：只做清理。打开时定下来，归档成功后 sub 变成已归档也不换界面 */
const isArchived = ref(props.sub.lifecycle === 'archived')
const title = computed(() => subscriptionTitle(props.sub))
const live = computed(() => liveRun(props.sub) !== null)
const bindingId = computed(() => {
  const value = props.sub.target.binding_id
  return typeof value === 'string' ? value : null
})

const defaults = ref<SubscriptionDefaultsView | null>(null)
const defaultsError = ref<unknown>(null)
const step = ref<'choose' | 'preview'>('choose')
const extra = reactive<Flags>({ cloud: false, strm: false })
const autoPreview = ref<CleanupPreview | null>(null)
const preview = ref<CleanupPreview | null>(null)
let previewFor: SubscriptionView | null = null
let previewFlags: Flags = { cloud: false, strm: false }
const busy = ref(false)
const error = ref<unknown>(null)

async function loadDefaults(): Promise<void> {
  defaultsError.value = null
  try {
    defaults.value = await api.defaults(new AbortController().signal)
  } catch (err) {
    if (!(err instanceof AbortError)) defaultsError.value = err
  }
}

watch(
  () => props.open,
  (open) => {
    if (!open) return
    isArchived.value = props.sub.lifecycle === 'archived'
    step.value = 'choose'
    extra.cloud = false
    extra.strm = false
    autoPreview.value = null
    preview.value = null
    previewFor = null
    error.value = null
    if (!isArchived.value) void loadDefaults()
  },
  { immediate: true },
)

/** 归档时按默认设置会顺带删的（已归档的不再管） */
const auto = computed<Flags>(() =>
  isArchived.value || !defaults.value
    ? { cloud: false, strm: false }
    : archiveDefaults(defaults.value.cleanup, bindingId.value),
)
const autoText = computed(() =>
  auto.value.cloud && auto.value.strm ? '网盘文件和 STRM' : auto.value.cloud ? '网盘文件' : 'STRM',
)
/** 能另外勾的：已归档的两样都能勾；没归档的只给默认不删的那一类 */
const extraOptions = computed(() => ({
  cloud: isArchived.value || !auto.value.cloud,
  strm: isArchived.value || !auto.value.strm,
}))
const extraFlags = computed<Flags>(() => ({ cloud: extra.cloud, strm: extra.strm }))
const extraChosen = computed(() => extraFlags.value.cloud || extraFlags.value.strm)
const archiveLabel = computed(() => {
  if (busy.value) return '正在处理…'
  if (extraChosen.value) return '归档，再列出要删的'
  return auto.value.cloud || auto.value.strm ? '归档并按默认设置删除' : '归档'
})

function bindingLabel(id: string): string {
  const binding = caps.data?.target_bindings.find((b) => b.binding_id === id)
  return binding ? `${providerLabel(binding.provider_id)} · ${binding.account_hint || id}` : id
}
const groups = computed(() => groupCleanup(preview.value?.actions ?? []))
const autoGroups = computed(() => groupCleanup(autoPreview.value?.actions ?? []))

async function guarded(run: () => Promise<void>): Promise<void> {
  if (busy.value) return
  busy.value = true
  error.value = null
  try {
    await run()
  } catch (err) {
    if (!(err instanceof AbortError) && !(err instanceof WriteOutcomeUnknownError)) {
      error.value = err
    }
  } finally {
    busy.value = false
  }
}

async function makePreview(sub: SubscriptionView, flags: Flags): Promise<void> {
  preview.value = await store.previewCleanup(sub, flags)
  previewFor = sub
  previewFlags = flags
  step.value = 'preview'
}

function archiveNow(): Promise<void> {
  return guarded(async () => {
    const flags = extraFlags.value
    const updated = await store.archive(props.sub)
    emit('archived', updated)
    if (flags.cloud || flags.strm) await makePreview(updated, flags)
    else emit('close')
  })
}

function peekAuto(): Promise<void> {
  return guarded(async () => {
    autoPreview.value = await store.previewCleanup(props.sub, { cloud: null, strm: null })
  })
}

function listCleanup(): Promise<void> {
  return guarded(() => makePreview(props.sub, { ...extraFlags.value }))
}

function repreview(): Promise<void> {
  const sub = previewFor ?? props.sub
  return guarded(() => makePreview(sub, previewFlags))
}

function confirmCleanup(): Promise<void> {
  const current = preview.value
  const sub = previewFor
  if (!current || !sub) return Promise.resolve()
  return guarded(async () => {
    emit('cleaned', await store.confirmCleanup(sub, current))
    emit('close')
  })
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === 'JOB_ALREADY_ACTIVE')
      return '有一轮正在跑：先在任务中心取消它，或者等它跑完再归档'
    if (err.code === 'REVISION_CONFLICT') return '订阅刚被别处改过，已经刷新，请再点一次'
    if (err.code === 'PLAN_STALE') return '预览过期或者文件变了，重新列一次'
    if (err.code === 'INVALID_STATE') return '要先归档才能清理'
  }
  return describeMediaError(err).message
}
const errorCode = computed(() => (error.value instanceof ApiError ? error.value.code : null))

const pendingIntent = computed(() => {
  for (const action of ['archive', 'cleanup-preview', 'cleanup-confirm']) {
    const intent = store.intentFor(action, props.sub.subscription_id)
    if (intent?.state === 'unknown') return { action, intent }
  }
  return null
})
function resendPending(): void {
  const action = pendingIntent.value?.action
  if (action === 'archive') void archiveNow()
  else if (action === 'cleanup-preview') void (previewFor ? repreview() : listCleanup())
  else if (action === 'cleanup-confirm') void confirmCleanup()
}
function openLatest(): void {
  if (props.sub.latest_job_id) emit('openJob', props.sub.latest_job_id)
}
</script>

<template>
  <Modal
    :open="open"
    :title="isArchived ? `清理：${title}` : `归档：${title}`"
    size="md"
    @close="emit('close')"
  >
    <div class="ad">
      <template v-if="step === 'choose'">
        <template v-if="!isArchived">
          <p class="ad-note">归档后不再运行，也不能再改；以后在列表里新建同一部作品会恢复它。</p>
          <p v-if="defaultsError" class="ad-error" role="alert">
            订阅默认设置没读到，不知道归档时会不会顺带删文件，先不让归档。
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="retry-defaults"
              @click="loadDefaults()"
            >
              重试
            </button>
          </p>
          <template v-else-if="defaults">
            <p v-if="!auto.cloud && !auto.strm" class="ad-note" data-test="auto-cleanup">
              按订阅默认设置，网盘文件和 STRM 都留着。
            </p>
            <div v-else class="ad-warn" data-test="auto-cleanup">
              <span
                >按订阅默认设置，归档时会自动删除这个订阅的{{
                  autoText
                }}，不再单独确认（在订阅的「设置」里改）。</span
              >
              <button
                v-if="!autoPreview"
                type="button"
                class="m-btn m-btn-sm m-btn-ghost"
                data-action="peek-auto"
                :disabled="busy"
                @click="peekAuto()"
              >
                先看看要删的
              </button>
            </div>
            <div v-if="autoPreview" class="ad-list" data-test="auto-list">
              <p v-if="autoGroups.length === 0" class="ad-muted">现在没有要删的。</p>
              <section v-for="g in autoGroups" :key="g.bindingId" class="ad-group">
                <h4 class="ad-account">{{ bindingLabel(g.bindingId) }}</h4>
                <ul class="ad-items">
                  <li v-for="f in g.cloud" :key="`c-${f.name}-${f.path}`">
                    {{ f.name }} · {{ formatBytes(f.size) }}
                  </li>
                  <li v-for="path in g.strm" :key="`s-${path}`">{{ path }}</li>
                </ul>
              </section>
            </div>
          </template>
          <p v-if="live" class="ad-warn" data-test="live-run">
            <span>有一轮正在跑：归档前先在任务中心取消它，或者等它跑完。</span>
            <button
              v-if="sub.latest_job_id"
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="open-latest"
              @click="openLatest"
            >
              查看这一轮
            </button>
          </p>
        </template>
        <p v-else class="ad-note">
          这个订阅已经归档。可以删掉它转存到网盘的文件和生成的 STRM：先列出来，确认了才删。
        </p>

        <fieldset
          v-if="(isArchived || defaults) && (extraOptions.cloud || extraOptions.strm)"
          class="ad-extra"
        >
          <legend>{{ isArchived ? '要删什么' : '顺便删掉（下一步先列出来，确认了才删）' }}</legend>
          <label v-if="extraOptions.cloud" class="ad-check">
            <input v-model="extra.cloud" type="checkbox" data-extra="cloud" :disabled="busy" />
            网盘里的文件
          </label>
          <label v-if="extraOptions.strm" class="ad-check">
            <input v-model="extra.strm" type="checkbox" data-extra="strm" :disabled="busy" />
            生成的 STRM
          </label>
        </fieldset>
      </template>

      <template v-else-if="preview">
        <p v-if="groups.length === 0" class="ad-note" data-test="nothing">
          没有要删的：这个订阅没转存过文件，或者文件已经不在了。
        </p>
        <template v-else>
          <p class="ad-note">
            确认后会删除下面这些（清单有效到
            {{ formatDateTime(preview.expires_at_ms) }}）：
          </p>
          <div class="ad-list">
            <section
              v-for="g in groups"
              :key="g.bindingId"
              class="ad-group"
              :data-binding="g.bindingId"
            >
              <h4 class="ad-account">{{ bindingLabel(g.bindingId) }}</h4>
              <p v-if="g.cloud.length > 0" class="ad-muted">
                网盘文件 {{ g.cloud.length }} 个，共 {{ formatBytes(g.cloudBytes) }}
              </p>
              <ul v-if="g.cloud.length > 0" class="ad-items">
                <li v-for="f in g.cloud" :key="`c-${f.name}-${f.path}`">
                  <b>{{ f.name }}</b> · {{ formatBytes(f.size) }}
                  <span v-if="f.path" class="ad-muted">{{ f.path }}</span>
                </li>
              </ul>
              <p v-if="g.strm.length > 0" class="ad-muted">STRM {{ g.strm.length }} 个</p>
              <ul v-if="g.strm.length > 0" class="ad-items">
                <li v-for="path in g.strm" :key="path">{{ path }}</li>
              </ul>
            </section>
          </div>
        </template>
      </template>

      <UnknownOutcome
        v-if="pendingIntent"
        :description="pendingIntent.intent.description"
        can-resend
        :busy="busy"
        @resend="resendPending"
        @dismiss="store.dismissIntent(pendingIntent.action, sub.subscription_id)"
      />
      <p v-if="error" class="ad-error" role="alert">
        {{ errorText(error) }}
        <button
          v-if="errorCode === 'JOB_ALREADY_ACTIVE' && sub.latest_job_id"
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-action="open-latest"
          @click="openLatest"
        >
          查看这一轮
        </button>
        <button
          v-if="errorCode === 'PLAN_STALE'"
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-action="repreview"
          :disabled="busy"
          @click="repreview()"
        >
          重新列
        </button>
      </p>
    </div>
    <template #footer>
      <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="emit('close')">
        {{ step === 'preview' && groups.length === 0 ? '关闭' : '取消' }}
      </button>
      <button
        v-if="step === 'choose' && !isArchived"
        type="button"
        class="m-btn m-btn-sm"
        :class="auto.cloud || auto.strm || extraChosen ? 'ad-danger' : 'm-btn-primary'"
        data-action="confirm-archive"
        :disabled="busy || !defaults"
        @click="archiveNow()"
      >
        {{ archiveLabel }}
      </button>
      <button
        v-if="step === 'choose' && isArchived"
        type="button"
        class="m-btn m-btn-sm m-btn-primary"
        data-action="list-cleanup"
        :disabled="busy || !extraChosen"
        @click="listCleanup()"
      >
        列出要删的
      </button>
      <button
        v-if="step === 'preview' && groups.length > 0"
        type="button"
        class="m-btn m-btn-sm ad-danger"
        data-action="confirm-cleanup"
        :disabled="busy"
        @click="confirmCleanup()"
      >
        {{ busy ? '正在提交…' : '确认删除' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.ad {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ad-note,
.ad-muted {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ad-muted {
  color: var(--m-text-3);
}
.ad-warn {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  margin: 0;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--state-warning) 40%, transparent);
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.ad-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.ad-extra {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
}
.ad-extra legend {
  padding: 0 4px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ad-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.ad-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 320px;
  overflow: auto;
}
.ad-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ad-account {
  margin: 0;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text);
}
.ad-items {
  margin: 0;
  padding-left: 18px;
  font-size: var(--fs-xs);
  color: var(--m-text-2);
  overflow-wrap: anywhere;
}
.ad-items .ad-muted {
  display: block;
  font-size: var(--fs-xs);
}
.ad-danger {
  color: #fff;
  background: var(--state-error);
  border-color: transparent;
}
.ad-danger:disabled {
  opacity: 0.6;
}
</style>
