<script setup lang="ts">
// features/strm/components/StrmTasks.vue —— STRM 任务列表（设计 6.3）
// 一个任务一行：账号、定时、上次结果、立即运行（开着的映射都跑全量）、编辑、运行记录、归档；
// 下面每条映射一行：开关、云盘目录 → 输出目录、产物数、单独跑全量 / 修复（用这条映射的 profile）。
// 开关映射时整张映射表一起提交（后端 path_mappings 整个替换）。
// 新建 / 编辑用抽屉（StrmTaskEditor）：保存失败时抽屉留着，原因写在里面；没收到结果时关掉抽屉，顶部接手。
// 下面「其他生成配置」列不属于任何任务的 profile（订阅单独建的、任务归档后留下的）：可以全量、修复、归档。
// 后端事实（strm_tasks.py、strm.py 的 trigger）：任务的「启用」只管定时，停用了照样能手动运行；
// 单条映射的全量要 profile 开着，修复不要求；增量要指定文件（生活事件、订阅流水线用），这里不给。
import { computed, onMounted, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { bindingLabel } from '@/api/media/directories'
import JobRunList from '@/features/media/components/JobRunList.vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import JobDrawer from '@/features/tasks/components/JobDrawer.vue'
import { useToast } from '@/composables/useToast'
import type { StrmProfileView, StrmTaskView } from '@/types/media'
import { useStrmApi } from '../api'
import { dirLabel, lastOutcome, looseOrigin, modeLabel, scheduleText } from '../strmView'
import type { DraftErrors, TaskSave } from '../taskDraft'
import { useStrmTasks } from '../useStrmTasks'
import StrmTaskEditor from './StrmTaskEditor.vue'

const api = useStrmApi()
const toast = useToast()
const now = ref(Date.now())
const openJob = ref<string | null>(null)
/** 回执提示上的「查看任务」 */
function showJob(id: string): void {
  now.value = Date.now()
  openJob.value = id
}
const store = useStrmTasks({ openJob: showJob })
const { loading, loadError, accounts, defaults, counts, busy, pending, rows, loose } = store
onMounted(() => void store.load())

const accountOf = (id: string) => accounts.value.find((a) => a.binding_id === id)
const accountText = (id: string) => bindingLabel(id, accounts.value)
const countText = (profile: StrmProfileView | null) => {
  if (!profile) return '还没生成'
  const n = counts[profile.profile_id]
  return n === undefined ? '产物 …' : n === null ? '产物 ?' : `产物 ${n.toLocaleString('en-US')}`
}
const DEFAULT_SCHEDULE = { enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' }
const artifactsLink = (profile: StrmProfileView) => ({
  name: 'strm-artifacts',
  query: { profile: profile.profile_id },
})

// ---- 运行记录 ----
const historyOf = ref<StrmTaskView | null>(null)
const historyKey = ref(0)
const fetchHistory = computed(() => {
  const id = historyOf.value?.task_id ?? ''
  return (cursor: string | null, signal?: AbortSignal) =>
    api.history(id, { cursor, limit: 20 }, signal)
})
function showHistory(task: StrmTaskView): void {
  now.value = Date.now()
  historyOf.value = task
  historyKey.value++
}
// ---- 新建、编辑 ----
/** 正在编辑哪个任务；id 是 null 时是新建 */
const editing = ref<{ id: string | null } | null>(null)
const editingTask = computed(() => {
  const id = editing.value?.id
  return id ? (store.tasks.value.find((t) => t.task_id === id) ?? null) : null
})
const saveError = ref<string | null>(null)
const saveErrors = ref<DraftErrors>({})
const saving = ref(false)

function openEditor(task: StrmTaskView | null): void {
  saveError.value = null
  saveErrors.value = {}
  editing.value = { id: task?.task_id ?? null }
}

async function onSave(save: TaskSave): Promise<void> {
  saving.value = true
  const result = await store.saveTask(editingTask.value, save)
  saving.value = false
  if (result.ok || result.unknown) {
    editing.value = null
    return
  }
  saveError.value = result.message ?? null
  saveErrors.value = result.errors ?? {}
}

// 编辑着的任务在重新读取后不见了（别处归档了）：关掉表单
watch(editingTask, (task) => {
  if (editing.value?.id && !task) {
    editing.value = null
    toast.warn('这个任务已经不在了（可能被归档了）')
  }
})

const mappingTitle = (task: StrmTaskView, index: number) => `${task.name} · 映射 ${index + 1}`
const profileSchedule = (p: StrmProfileView) =>
  scheduleText(p.schedule ?? DEFAULT_SCHEDULE, p.next_run_at ? Date.parse(p.next_run_at) : null)
const hasEnabled = (task: StrmTaskView) => (task.path_mappings ?? []).some((m) => m.enabled)
const NO_PROFILE = '任务保存成功后才能单独运行'
const fullTitle = (profile: StrmProfileView | null) =>
  !profile
    ? NO_PROFILE
    : profile.enabled
      ? '扫描这个云盘目录，重新生成这条映射'
      : '这条映射关着，开了才能全量生成'
const checked = (e: Event) => (e.target as HTMLInputElement).checked

/** 开关是受控的：写完（成功或失败）都按最新的数据摆回去，失败时不会停在点过的样子 */
async function syncAfter(
  e: Event,
  run: () => Promise<unknown>,
  latest: () => boolean,
): Promise<void> {
  const input = e.target as HTMLInputElement
  await run()
  input.checked = latest()
}
const taskEnabled = (id: string) =>
  store.tasks.value.find((t) => t.task_id === id)?.enabled ?? false
const mappingEnabled = (taskId: string, mappingId: string) =>
  store.tasks.value
    .find((t) => t.task_id === taskId)
    ?.path_mappings?.find((m) => m.mapping_id === mappingId)?.enabled ?? false
</script>

<template>
  <section class="st" aria-labelledby="st-title">
    <header class="st-head">
      <div class="st-intro">
        <h2 id="st-title" class="st-title">STRM 任务</h2>
        <p class="st-lead">
          每个任务把一个网盘账号里的目录生成本机的 STRM
          文件，一个目录一条映射；「立即运行」把开着的映射都全量生成一遍。
        </p>
      </div>
      <button
        type="button"
        class="m-btn m-btn-primary"
        data-action="new-task"
        :disabled="loading"
        @click="openEditor(null)"
      >
        <Icon name="plus" :size="15" />新建任务
      </button>
    </header>

    <UnknownOutcome
      v-if="pending"
      :description="pending.intent.description"
      can-resend
      :busy="busy.pending"
      @resend="store.resend()"
      @dismiss="store.dismiss()"
    />
    <LoadingCard v-if="loading" message="正在读取 STRM 任务…" />
    <div v-else-if="loadError" data-test="load-error">
      <ErrorCard
        title="STRM 任务没读到"
        :message="loadError.message || loadError.title"
        :retry="() => void store.load()"
      />
    </div>
    <EmptyState
      v-else-if="rows.length === 0"
      data-test="no-tasks"
      icon="folder"
      title="还没有 STRM 任务"
      description="新建一个任务，选网盘账号和要生成的目录。"
    >
      <button
        type="button"
        class="m-btn m-btn-sm m-btn-primary"
        data-action="new-task"
        @click="openEditor(null)"
      >
        新建任务
      </button>
    </EmptyState>
    <ul v-else class="st-list">
      <li
        v-for="r in rows"
        :key="r.task.task_id"
        class="st-task m-card"
        :class="{ 'is-off': !r.task.enabled }"
        :data-task="r.task.task_id"
      >
        <div class="st-task-head">
          <label
            class="st-switch"
            :title="r.task.enabled ? '停用后不再定时运行，手动运行不受影响' : '启用后按定时运行'"
          >
            <input
              type="checkbox"
              role="switch"
              class="m-switch"
              data-action="toggle-task"
              :aria-label="`启用「${r.task.name}」`"
              :checked="r.task.enabled"
              :disabled="busy[r.task.task_id]"
              @change="
                syncAfter(
                  $event,
                  () => store.toggleTask(r.task, checked($event)),
                  () => taskEnabled(r.task.task_id),
                )
              "
            />
          </label>
          <div class="st-task-main">
            <div class="st-task-line">
              <strong class="st-name">{{ r.task.name }}</strong>
              <JobStatus v-if="r.task.last_state" :state="r.task.last_state" />
            </div>
            <p class="st-meta">
              <span>{{ accountText(r.task.binding_id) }}</span>
              <span>{{
                r.task.enabled
                  ? scheduleText(r.task.schedule ?? DEFAULT_SCHEDULE, r.task.next_run_at_ms)
                  : '已停用，不定时运行'
              }}</span>
            </p>
          </div>
          <div class="st-actions">
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-primary"
              data-action="run"
              :title="hasEnabled(r.task) ? '开着的映射都全量生成一遍' : '没有开着的映射'"
              :disabled="busy[r.task.task_id] || !hasEnabled(r.task)"
              @click="store.runTask(r.task)"
            >
              <Icon name="play" :size="14" />立即运行
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="edit"
              :disabled="busy[r.task.task_id]"
              @click="openEditor(r.task)"
            >
              <Icon name="edit" :size="14" />编辑
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="history"
              @click="showHistory(r.task)"
            >
              <Icon name="clock" :size="14" />运行记录
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="archive"
              :aria-label="`归档「${r.task.name}」`"
              :disabled="busy[r.task.task_id]"
              @click="store.archiveTask(r.task)"
            >
              <Icon name="trash" :size="14" />
            </button>
          </div>
        </div>
        <ul v-if="r.mappings.length > 0" class="st-maps" aria-label="映射">
          <li
            v-for="(m, i) in r.mappings"
            :key="m.mapping.mapping_id"
            class="st-map"
            :class="{ 'is-off': !m.mapping.enabled }"
            :data-mapping="m.mapping.mapping_id"
          >
            <input
              type="checkbox"
              role="switch"
              class="m-switch"
              data-action="toggle-mapping"
              :aria-label="`启用${mappingTitle(r.task, i)}`"
              :checked="m.mapping.enabled"
              :disabled="busy[r.task.task_id]"
              @change="
                syncAfter(
                  $event,
                  () => store.toggleMapping(r.task, m.mapping.mapping_id, checked($event)),
                  () => mappingEnabled(r.task.task_id, m.mapping.mapping_id),
                )
              "
            />
            <span class="st-cloud">
              <Icon name="folder" :size="14" />
              {{ dirLabel(accountOf(r.task.binding_id), m.mapping.cloud_root_id) }}
            </span>
            <span class="st-arrow" aria-hidden="true">→</span>
            <span class="st-out">
              <Icon name="layers" :size="14" />
              <span class="st-path">{{ m.mapping.output_root }}</span>
            </span>
            <RouterLink
              v-if="m.profile"
              class="st-count m-num"
              data-test="artifact-count"
              :to="artifactsLink(m.profile)"
              >{{ countText(m.profile) }}</RouterLink
            >
            <span v-else class="st-count m-num" data-test="artifact-count">{{
              countText(m.profile)
            }}</span>
            <span class="st-map-actions">
              <button
                type="button"
                class="m-btn m-btn-sm m-btn-ghost"
                data-action="full"
                :title="fullTitle(m.profile)"
                :disabled="!m.profile?.enabled || busy[m.profile.profile_id]"
                @click="m.profile && store.runProfile(m.profile, 'full', mappingTitle(r.task, i))"
              >
                全量
              </button>
              <button
                type="button"
                class="m-btn m-btn-sm m-btn-ghost"
                data-action="repair"
                :title="
                  m.profile ? '按现在的设置重写已经生成的文件（改了播放地址后用）' : NO_PROFILE
                "
                :disabled="!m.profile || busy[m.profile.profile_id]"
                @click="m.profile && store.runProfile(m.profile, 'repair', mappingTitle(r.task, i))"
              >
                修复
              </button>
            </span>
          </li>
        </ul>
        <p v-else class="st-empty-maps">还没有映射：编辑任务，加一个要生成的目录。</p>
      </li>
    </ul>
    <section
      v-if="!loading && !loadError && loose.length > 0"
      class="st-loose"
      data-test="loose-profiles"
      aria-labelledby="st-loose-title"
    >
      <h3 id="st-loose-title" class="st-loose-title">其他生成配置</h3>
      <p class="st-lead">
        不属于任何任务的生成配置：订阅单独建的，或者任务归档后留下的。改设置要在订阅或任务里改。
      </p>
      <ul class="st-maps">
        <li
          v-for="p in loose"
          :key="p.profile_id"
          class="st-map st-loose-row"
          :class="{ 'is-off': !p.enabled }"
          :data-profile="p.profile_id"
        >
          <div class="st-loose-main">
            <div class="st-task-line">
              <strong class="st-name">{{ p.name }}</strong>
              <JobStatus
                v-if="lastOutcome(p.last_outcome)"
                v-bind="lastOutcome(p.last_outcome) ?? { state: '' }"
              />
              <span v-if="!p.enabled" class="st-tag">已停用</span>
            </div>
            <p class="st-meta">
              <span>{{ accountText(p.binding_id) }}</span>
              <span>{{ modeLabel(p.mode) }}</span>
              <span>{{ p.enabled ? profileSchedule(p) : '不定时运行' }}</span>
              <span>{{ looseOrigin(p) }}</span>
            </p>
            <p class="st-loose-dirs">
              <span class="st-cloud">
                <Icon name="folder" :size="14" />
                {{ dirLabel(accountOf(p.binding_id), p.cloud_root_id) }}
              </span>
              <span class="st-arrow" aria-hidden="true">→</span>
              <span class="st-out">
                <Icon name="layers" :size="14" />
                <span class="st-path">{{ p.output_root }}</span>
              </span>
              <RouterLink
                class="st-count m-num"
                data-test="artifact-count"
                :to="artifactsLink(p)"
                >{{ countText(p) }}</RouterLink
              >
            </p>
          </div>
          <span class="st-map-actions">
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="full"
              :title="p.enabled ? '扫描这个云盘目录，重新生成一遍' : '停用了，不能全量生成'"
              :disabled="!p.enabled || busy[p.profile_id]"
              @click="store.runProfile(p, 'full', p.name)"
            >
              全量
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="repair"
              title="按现在的设置重写已经生成的文件（改了播放地址后用）"
              :disabled="busy[p.profile_id]"
              @click="store.runProfile(p, 'repair', p.name)"
            >
              修复
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="archive"
              :aria-label="`归档「${p.name}」`"
              :disabled="busy[p.profile_id]"
              @click="store.archiveProfile(p)"
            >
              <Icon name="trash" :size="14" />
            </button>
          </span>
        </li>
      </ul>
    </section>
    <Drawer
      :open="historyOf !== null"
      :title="historyOf ? `运行记录：${historyOf.name}` : '运行记录'"
      width="720px"
      @close="historyOf = null"
    >
      <div v-if="historyOf" data-test="task-history">
        <JobRunList
          :fetch-page="fetchHistory"
          :scope="historyOf.task_id"
          :now="now"
          :reload-key="historyKey"
          empty-text="还没跑过：点「立即运行」，或者等定时到点。"
          @open="openJob = $event"
        />
      </div>
    </Drawer>
    <JobDrawer :job-id="openJob" :now="now" @close="openJob = null" />
    <StrmTaskEditor
      :open="editing !== null"
      :task="editingTask"
      :accounts="accounts"
      :defaults="defaults"
      :busy="saving"
      :error="saveError"
      :server-errors="saveErrors"
      @close="editing = null"
      @save="onSave"
    />
  </section>
</template>

<style scoped>
.st-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px 24px;
  margin: 16px 0 14px;
}
.st-intro {
  min-width: 0;
  max-width: 760px;
}
.st-title {
  margin: 0 0 4px;
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--m-text);
}
.st-lead {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.st-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.st-task {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px;
}
.st-task.is-off .st-maps {
  opacity: 0.6;
}
.st-task-head {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
}
.st-task-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.st-task-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}
.st-name {
  font-size: var(--fs-base);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.st-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.st-actions,
.st-map-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.st-maps {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
}
.st-map {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto minmax(0, 1.2fr) auto auto;
  align-items: center;
  gap: 8px 12px;
  padding: 8px 12px;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.st-map + .st-map {
  border-top: 1px solid var(--m-line);
}
.st-map.is-off {
  color: var(--m-text-3);
}
.st-cloud,
.st-out {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.st-path {
  overflow-wrap: anywhere;
}
.st-arrow {
  color: var(--accent);
}
.st-count {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
  white-space: nowrap;
}
a.st-count {
  color: var(--accent);
  text-decoration: none;
}
a.st-count:hover {
  text-decoration: underline;
}
.st-loose {
  margin-top: 24px;
}
.st-loose-title {
  margin: 0 0 4px;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.st-loose .st-maps {
  margin-top: 10px;
}
.st-loose-row {
  grid-template-columns: minmax(0, 1fr) auto;
}
.st-loose-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.st-loose-dirs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  margin: 0;
}
.st-tag {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.st-empty-maps {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
@media (max-width: 900px) {
  .st-task-head {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .st-actions {
    grid-column: 1 / -1;
  }
  .st-map {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .st-arrow {
    display: none;
  }
  .st-out,
  .st-count,
  .st-map-actions {
    grid-column: 2;
  }
  /* 「其他生成配置」没有开关：上面 .st-map 的两列会盖掉它的列设置，长路径占满第一列，
     按钮落到宽度为 0 的第二列、撑出屏幕。这里改成一列，按钮放在下面 */
  .st-map.st-loose-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .st-loose-row .st-map-actions {
    grid-column: 1;
  }
}
</style>
