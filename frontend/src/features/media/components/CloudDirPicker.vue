<script lang="ts">
/** 选中的网盘目录：账号 + 目录 ID（保存时两个一起提交） */
export interface DirTarget {
  binding_id: string
  root_id: string
}
</script>

<script setup lang="ts">
// features/media/components/CloudDirPicker.vue —— 选网盘账号和目录（设计第 7 节）
// 界面照秒传的 Rapid115TargetPicker：账号 + 面包屑 + 子目录分页，数据源换成原生的 /directories。
// 换账号时目录换成那个账号的默认目录（default_root_id）；读目录失败时停在原来的位置，可以重试。
// v-model 是 { binding_id, root_id }，保存订阅时两个一起提交。
// 浏览时可以新建、改名、删除目录（/directory-actions）：先让后端检查、列出要做的，确认了才做，做完重读这一层。
// 删除连里面的一起删（recursive），确认框写明有多少；现在选中的目录和它的上层不让删。
import { computed, onBeforeUnmount, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { AbortError } from '@/api/errors'
import { describeMediaError } from '@/api/media/errors'
import { providerLabel, rootIdOf, useMediaDirectoriesApi } from '@/api/media/directories'
import {
  DirectoryActionError,
  useDirectoryActions,
  type DirectoryActionRequest,
} from '@/api/media/directoryActions'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { usePrompt } from '@/composables/usePrompt'
import { useToast } from '@/composables/useToast'
import type { CloudAccountView, DirectoryPlan, DirEntry } from '@/types/media'

interface Crumb {
  id: string
  name: string
}

const PAGE = 100

const props = withDefaults(
  defineProps<{
    accounts: CloudAccountView[]
    modelValue: DirTarget | null
    disabled?: boolean
    /**
     * 只改一个账号的默认目录、前面已经写了是哪个账号时（订阅设置的每个账号的默认目录）：
     * 不显示账号下拉，目录也不再写「账号默认目录」
     */
    hideAccount?: boolean
  }>(),
  { disabled: false, hideAccount: false },
)
const emit = defineEmits<{ 'update:modelValue': [target: DirTarget] }>()
const api = useMediaDirectoriesApi()
const dirActions = useDirectoryActions()
const { prompt } = usePrompt()
const { confirm } = useConfirm()
const toast = useToast()

const open = ref(false)
const crumbs = ref<Crumb[]>([])
const folders = ref<DirEntry[]>([])
const nextCursor = ref<string | null>(null)
const loading = ref(false)
const error = ref('')
// 通过浏览选中的目录记下完整路径；手填或后端给的目录只知道 ID
const picked = ref<{ binding_id: string; root_id: string; path: Crumb[] } | null>(null)
let pending: { path: Crumb[]; cursor: string | null } | null = null
let controller: AbortController | null = null

const account = computed(
  () => props.accounts.find((a) => a.binding_id === props.modelValue?.binding_id) ?? null,
)

const label = computed(() => {
  const target = props.modelValue
  if (!target) return '未选择'
  if (account.value && target.root_id === rootIdOf(account.value.provider_id)) return '根目录'
  if (picked.value?.binding_id === target.binding_id && picked.value.root_id === target.root_id) {
    return picked.value.path
      .slice(1)
      .map((c) => c.name)
      .join(' / ')
  }
  if (!props.hideAccount && account.value && target.root_id === account.value.default_root_id) {
    return `账号默认目录（ID ${target.root_id}）`
  }
  return `目录 ID ${target.root_id}`
})

function accountLabel(a: CloudAccountView): string {
  const state = a.state === 'verified' ? '' : '（未核验）'
  return `${providerLabel(a.provider_id)} · ${a.name}${state}`
}

async function load(path: Crumb[], cursor: string | null = null): Promise<void> {
  const target = account.value
  if (!target) return
  controller?.abort('superseded')
  const request = new AbortController()
  controller = request
  pending = { path, cursor }
  loading.value = true
  error.value = ''
  try {
    const page = await api.directories(
      { binding_id: target.binding_id, parent_id: path[path.length - 1].id, cursor, limit: PAGE },
      request.signal,
    )
    if (controller !== request) return
    const dirs = page.items.filter((entry) => entry.is_dir)
    folders.value = cursor ? [...folders.value, ...dirs] : dirs
    crumbs.value = path
    nextCursor.value = page.next_cursor ?? null
  } catch (err) {
    if (controller !== request || request.signal.aborted) return
    const view = describeMediaError(err)
    error.value =
      view.message && view.message !== view.title ? `${view.title}：${view.message}` : view.title
  } finally {
    if (controller === request) {
      loading.value = false
      controller = null
    }
  }
}

function toggle(): void {
  open.value = !open.value
  if (!open.value || !account.value) return
  void load([{ id: rootIdOf(account.value.provider_id), name: '根目录' }])
}

function enter(folder: DirEntry): void {
  void load([...crumbs.value, { id: folder.file_id, name: folder.name }])
}

function toCrumb(index: number): void {
  void load(crumbs.value.slice(0, index + 1))
}

function more(): void {
  if (nextCursor.value) void load(crumbs.value, nextCursor.value)
}

function retry(): void {
  if (pending) void load(pending.path, pending.cursor)
}

// ---- 新建、改名、删除 ----
/** 正在检查或执行时的说明；有值时其他按钮都点不了 */
const busy = ref<string | null>(null)
const actionError = ref('')
let actionController: AbortController | null = null
const BAD_CHARS = /[/\\<>:"|?*\u0000-\u001f\u007f]/

function nameProblem(name: string): string | null {
  if (!name) return '名称不能空着'
  if (BAD_CHARS.test(name)) return '名称里不能有 / \\ : * ? " < > | 这些字符'
  if (/[ .]$/.test(name)) return '名称不能以空格或点结尾'
  if (new TextEncoder().encode(name).length > 255) return '名称太长了'
  return null
}

interface ActionPlan {
  request: DirectoryActionRequest
  description: string
  checking: string
  doing: string
  ask: (plan: DirectoryPlan) => {
    title: string
    message: string
    okText: string
    danger?: boolean
  }
  done: string
  after?: () => void
}

async function runAction(action: ActionPlan): Promise<void> {
  if (busy.value) return
  actionController?.abort('superseded')
  const controller = new AbortController()
  actionController = controller
  actionError.value = ''
  try {
    busy.value = action.checking
    const plan = await dirActions.preview(action.request, action.description, controller.signal)
    busy.value = null
    if (!(await confirm(action.ask(plan)))) return
    busy.value = action.doing
    await dirActions.confirm(plan, action.description, controller.signal)
    toast.success(action.done)
    action.after?.()
    busy.value = null
    await load(crumbs.value)
  } catch (err) {
    if (err instanceof AbortError) return
    busy.value = null
    if (err instanceof WriteOutcomeUnknownError) {
      actionError.value = '没收到结果：不确定做没做成，已重新读取这一层，请核对'
      await load(crumbs.value)
    } else if (err instanceof DirectoryActionError) {
      actionError.value = err.message
    } else {
      actionError.value = describeMediaError(err).message
    }
  } finally {
    busy.value = null
    if (actionController === controller) actionController = null
  }
}

async function askName(opts: { title: string; message: string; defaultValue?: string }) {
  const raw = await prompt({ ...opts, placeholder: '文件夹名称', okText: '下一步' })
  if (raw === null) return null
  const name = raw.trim()
  const problem = nameProblem(name)
  if (problem) {
    actionError.value = problem
    return null
  }
  return name
}

async function makeDir(): Promise<void> {
  const target = account.value
  const here = crumbs.value[crumbs.value.length - 1]
  if (!target || !here || busy.value) return
  actionError.value = ''
  const name = await askName({ title: '新建文件夹', message: `建在「${here.name}」里` })
  if (name === null) return
  await runAction({
    request: {
      operation: 'mkdir',
      binding_id: target.binding_id,
      target_parent_id: here.id,
      name,
    },
    description: `新建文件夹：${name}`,
    checking: '正在检查…',
    doing: '正在新建…',
    ask: () => ({
      title: '新建文件夹？',
      message: `在「${here.name}」里新建「${name}」。`,
      okText: '新建',
    }),
    done: `已新建文件夹「${name}」`,
  })
}

function renameInPaths(id: string, name: string): void {
  const rename = (path: Crumb[]) => path.map((c) => (c.id === id ? { ...c, name } : c))
  crumbs.value = rename(crumbs.value)
  if (picked.value) picked.value = { ...picked.value, path: rename(picked.value.path) }
}

async function renameDir(folder: DirEntry): Promise<void> {
  const target = account.value
  if (!target || busy.value) return
  actionError.value = ''
  const name = await askName({
    title: '改名',
    message: `「${folder.name}」改成：`,
    defaultValue: folder.name,
  })
  if (name === null || name === folder.name) return
  await runAction({
    request: {
      operation: 'rename',
      binding_id: target.binding_id,
      file_ids: [folder.file_id],
      name,
    },
    description: `目录改名：${folder.name} → ${name}`,
    checking: '正在检查…',
    doing: '正在改名…',
    ask: () => ({
      title: '改名？',
      message: `「${folder.name}」改名为「${name}」。`,
      okText: '改名',
    }),
    done: `已改名为「${name}」`,
    after: () => renameInPaths(folder.file_id, name),
  })
}

/** 现在选中的目录或者它的上层（只知道通过浏览选中的路径） */
function inSelection(id: string): boolean {
  const target = props.modelValue
  if (!target) return false
  if (target.root_id === id) return true
  const path = picked.value
  return Boolean(
    path &&
    path.binding_id === target.binding_id &&
    path.root_id === target.root_id &&
    path.path.some((c) => c.id === id),
  )
}

function deleteMessage(folder: DirEntry, plan: DirectoryPlan): string {
  const inside = plan.actions
    .map((change) => change.before)
    .filter(
      (entry): entry is NonNullable<typeof entry> => !!entry && entry.file_id !== folder.file_id,
    )
  const files = inside.filter((entry) => !entry.is_dir).length
  const dirs = inside.filter((entry) => entry.is_dir).length
  const parts = [files > 0 ? `${files} 个文件` : null, dirs > 0 ? `${dirs} 个文件夹` : null].filter(
    Boolean,
  )
  const extra = parts.length > 0 ? `，连同里面的 ${parts.join('、')}` : ''
  return `会删除网盘里的「${folder.name}」${extra}。删除后不能撤销。`
}

async function deleteDir(folder: DirEntry): Promise<void> {
  const target = account.value
  if (!target || busy.value) return
  actionError.value = ''
  if (inSelection(folder.file_id)) {
    actionError.value = '这是现在选中的目录（或者它的上层），先换一个目录再删'
    return
  }
  await runAction({
    request: {
      operation: 'delete',
      binding_id: target.binding_id,
      file_ids: [folder.file_id],
      recursive: true,
    },
    description: `删除目录：${folder.name}`,
    checking: '正在列出要删的…',
    doing: '正在删除…',
    ask: (plan) => ({
      title: `删除「${folder.name}」？`,
      message: deleteMessage(folder, plan),
      okText: '删除',
      danger: true,
    }),
    done: `已删除「${folder.name}」`,
  })
}

function pickHere(): void {
  const target = account.value
  const here = crumbs.value[crumbs.value.length - 1]
  if (!target || !here) return
  picked.value = { binding_id: target.binding_id, root_id: here.id, path: [...crumbs.value] }
  emit('update:modelValue', { binding_id: target.binding_id, root_id: here.id })
  open.value = false
}

function onAccount(event: Event): void {
  const next = props.accounts.find(
    (a) => a.binding_id === (event.target as HTMLSelectElement).value,
  )
  if (!next) return
  controller?.abort('superseded')
  open.value = false
  folders.value = []
  crumbs.value = []
  emit('update:modelValue', { binding_id: next.binding_id, root_id: next.default_root_id })
}

onBeforeUnmount(() => {
  controller?.abort('closed')
  controller = null
  actionController?.abort('closed')
  actionController = null
})
</script>

<template>
  <div class="cdp" :class="{ 'is-open': open }">
    <p v-if="accounts.length === 0" class="cdp-note">
      还没有可用的网盘账号，先到「配置」里绑定网盘。
    </p>
    <template v-else>
      <div class="cdp-row">
        <select
          v-if="!hideAccount"
          class="m-select cdp-account"
          :value="modelValue?.binding_id ?? ''"
          aria-label="网盘账号"
          :disabled="disabled"
          @change="onAccount"
        >
          <option v-if="!account" value="" disabled>选择账号</option>
          <option v-for="a in accounts" :key="a.binding_id" :value="a.binding_id">
            {{ accountLabel(a) }}
          </option>
        </select>
        <span class="cdp-path" :title="label">
          <Icon name="folder" :size="15" />
          <span data-test="dir-label">{{ label }}</span>
        </span>
        <button
          v-if="account"
          type="button"
          class="m-btn m-btn-ghost m-btn-sm"
          data-test="toggle-browser"
          :aria-expanded="open"
          :disabled="disabled"
          @click="toggle"
        >
          {{ open ? '收起' : '选择目录' }}
        </button>
      </div>

      <div v-if="open" class="cdp-browser" :aria-busy="loading">
        <nav class="cdp-crumbs" aria-label="正在浏览的目录">
          <button
            v-for="(crumb, index) in crumbs"
            :key="crumb.id"
            type="button"
            class="cdp-crumb"
            data-crumb
            :disabled="loading || busy !== null || index === crumbs.length - 1"
            @click="toCrumb(index)"
          >
            {{ crumb.name }}
          </button>
        </nav>
        <p v-if="error" class="cdp-error" role="alert">
          <Icon name="alert" :size="14" />
          <span>{{ error }}</span>
          <button
            type="button"
            class="cdp-retry"
            data-test="retry"
            :disabled="loading"
            @click="retry"
          >
            重试
          </button>
        </p>
        <p v-if="actionError" class="cdp-error" role="alert">
          <Icon name="alert" :size="14" />
          <span>{{ actionError }}</span>
        </p>
        <p v-if="busy" class="cdp-note" data-test="dir-busy" role="status">{{ busy }}</p>
        <ul v-if="folders.length > 0" class="cdp-list">
          <li v-for="folder in folders" :key="folder.file_id" class="cdp-item">
            <button
              type="button"
              class="cdp-folder"
              :data-folder="folder.file_id"
              :disabled="loading || busy !== null"
              :aria-label="`打开目录 ${folder.name}`"
              @click="enter(folder)"
            >
              <Icon name="folder" :size="15" />
              <span class="cdp-name">{{ folder.name }}</span>
              <Icon class="cdp-go" name="chevronRight" :size="14" />
            </button>
            <button
              type="button"
              class="cdp-tool"
              :data-rename="folder.file_id"
              :disabled="loading || busy !== null"
              :aria-label="`改名 ${folder.name}`"
              title="改名"
              @click="renameDir(folder)"
            >
              <Icon name="edit" :size="13" />
            </button>
            <button
              type="button"
              class="cdp-tool cdp-tool-danger"
              :data-delete="folder.file_id"
              :disabled="loading || busy !== null"
              :aria-label="`删除 ${folder.name}`"
              title="删除"
              @click="deleteDir(folder)"
            >
              <Icon name="trash" :size="13" />
            </button>
          </li>
        </ul>
        <p v-else-if="loading" class="cdp-note">正在读取…</p>
        <p v-else-if="!error" class="cdp-note">这里没有子目录，可以直接存到这里</p>
        <div class="cdp-actions">
          <button
            type="button"
            class="m-btn m-btn-ghost m-btn-sm cdp-mkdir"
            data-test="mkdir"
            :disabled="loading || busy !== null || crumbs.length === 0"
            @click="makeDir"
          >
            <Icon name="plus" :size="13" />新建文件夹
          </button>
          <button
            v-if="nextCursor"
            type="button"
            class="m-btn m-btn-ghost m-btn-sm"
            data-test="more-folders"
            :disabled="loading || busy !== null"
            @click="more"
          >
            加载更多
          </button>
          <button
            type="button"
            class="m-btn m-btn-primary m-btn-sm"
            data-test="pick-here"
            :disabled="loading || busy !== null || crumbs.length === 0"
            @click="pickHere"
          >
            存到这里
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.cdp {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cdp-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.cdp-account {
  min-width: 180px;
}
.cdp-path {
  flex: 1;
  min-width: 160px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.cdp-browser {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-sm, 8px);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
}
.cdp-crumbs {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 4px;
}
.cdp-crumb {
  padding: 2px 6px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: var(--accent);
  font: inherit;
  font-size: var(--fs-sm);
  cursor: pointer;
}
.cdp-crumb:not(:last-child)::after {
  content: ' /';
  color: var(--m-text-3);
}
.cdp-crumb:disabled {
  color: var(--m-text);
  cursor: default;
}
.cdp-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 260px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.cdp-folder {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: var(--m-text);
  font: inherit;
  font-size: var(--fs-sm);
  text-align: left;
  cursor: pointer;
}
.cdp-folder:hover:not(:disabled) {
  background: var(--m-fill-2);
}
.cdp-name {
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.cdp-go {
  color: var(--m-text-3);
}
.cdp-note {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.cdp-error {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.cdp-retry {
  border: 0;
  background: none;
  color: var(--accent);
  font: inherit;
  cursor: pointer;
}
.cdp-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.cdp-mkdir {
  margin-right: auto;
}
.cdp-item {
  display: flex;
  align-items: center;
  gap: 2px;
}
.cdp-tool {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: var(--m-text-3);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.12s ease;
}
.cdp-item:hover .cdp-tool,
.cdp-item:focus-within .cdp-tool {
  opacity: 1;
}
.cdp-tool:hover:not(:disabled) {
  background: var(--m-fill-2);
  color: var(--m-text);
}
.cdp-tool-danger:hover:not(:disabled) {
  color: var(--state-error);
}
.cdp-tool:disabled {
  cursor: default;
}
@media (hover: none) {
  .cdp-tool {
    opacity: 1;
  }
}
</style>
