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
import { computed, onBeforeUnmount, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { describeMediaError } from '@/api/media/errors'
import { rootIdOf, useMediaDirectoriesApi } from '@/api/media/directories'
import type { CloudAccountView, DirEntry } from '@/types/media'

interface Crumb {
  id: string
  name: string
}

const PAGE = 100
const PROVIDERS: Record<CloudAccountView['provider_id'], string> = {
  pan115: '115',
  quark: '夸克',
  uc: 'UC',
  cloud189: '天翼',
}

const props = withDefaults(
  defineProps<{
    accounts: CloudAccountView[]
    modelValue: DirTarget | null
    disabled?: boolean
  }>(),
  { disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [target: DirTarget] }>()
const api = useMediaDirectoriesApi()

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
  if (account.value && target.root_id === account.value.default_root_id) {
    return `账号默认目录（ID ${target.root_id}）`
  }
  return `目录 ID ${target.root_id}`
})

function accountLabel(a: CloudAccountView): string {
  const state = a.state === 'verified' ? '' : '（未核验）'
  return `${PROVIDERS[a.provider_id] ?? a.provider_id} · ${a.name}${state}`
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
            :disabled="loading || index === crumbs.length - 1"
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
        <ul v-if="folders.length > 0" class="cdp-list">
          <li v-for="folder in folders" :key="folder.file_id">
            <button
              type="button"
              class="cdp-folder"
              :data-folder="folder.file_id"
              :disabled="loading"
              :aria-label="`打开目录 ${folder.name}`"
              @click="enter(folder)"
            >
              <Icon name="folder" :size="15" />
              <span class="cdp-name">{{ folder.name }}</span>
              <Icon class="cdp-go" name="chevronRight" :size="14" />
            </button>
          </li>
        </ul>
        <p v-else-if="loading" class="cdp-note">正在读取…</p>
        <p v-else-if="!error" class="cdp-note">这里没有子目录，可以直接存到这里</p>
        <div class="cdp-actions">
          <button
            v-if="nextCursor"
            type="button"
            class="m-btn m-btn-ghost m-btn-sm"
            data-test="more-folders"
            :disabled="loading"
            @click="more"
          >
            加载更多
          </button>
          <button
            type="button"
            class="m-btn m-btn-primary m-btn-sm"
            data-test="pick-here"
            :disabled="loading || crumbs.length === 0"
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
</style>
