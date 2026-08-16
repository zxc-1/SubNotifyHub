<script setup lang="ts">
// features/crawler/components/CrawlerSettingsModal.vue —— crawler 快捷设置 modal
// 本弹窗只保留投递目标、115 默认目录选择、通知开关与外部搜索站点。
// browser_type 与 CloudDrive2 连接/路径编辑已收口到配置页；这里不再写回这些字段。

import { computed, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import Modal from '@/components/Modal.vue'
import { useToast } from '@/composables/useToast'
import { useCrawlerStore } from '../store'
import { useCrawlerApi, type Cloud115DownpathItem, type Cloud115FolderItem } from '../api'
import {
  DEFAULT_SEARCH_PROVIDERS,
  normalizeSearchProviders,
  type SearchProvider,
} from '../searchProviders'

interface Props {
  open: boolean
}
const props = defineProps<Props>()
const emit = defineEmits<{ (e: 'close'): void }>()

const store = useCrawlerStore()
const api = useCrawlerApi()
const toast = useToast()

const target = ref<'115' | 'cd2'>('115')
const selected115Cid = ref<number | null>(null)
const selected115Label = ref('')
const notifyEnabled = ref(true)
const loading = ref(false)
const saving = ref(false)

interface SettingsView {
  defaults?: {
    target?: string
    save_path?: string
    save_path_115?: string
    save_path_cd2?: string
    directory_cid_115?: number | string | null
    directory_label_115?: string
  }
  notify_enabled?: boolean
  [key: string]: unknown
}

interface ProviderRow extends SearchProvider {
  id: string
}

let providerRowSeq = 0
const providerRows = ref<ProviderRow[]>([])
const expandedProviderIds = ref<Set<string>>(new Set())

interface Cloud115PathPart {
  cid: number
  name: string
}

const cloud115Roots = ref<Cloud115DownpathItem[]>([])
const cloud115RootsLoaded = ref(false)
const cloud115RootsLoading = ref(false)
const cloud115FoldersLoadingCid = ref<number | null>(null)
const cloud115Error = ref('')
const cloud115Path = ref<Cloud115PathPart[]>([])
const cloud115ChildrenByCid = ref<Record<string, Cloud115FolderItem[]>>({})

const selected115LabelText = computed(() => String(selected115Label.value ?? '').trim())
const active115Cid = computed<number | null>(() => {
  const tail = cloud115Path.value[cloud115Path.value.length - 1]
  return tail ? tail.cid : null
})
const active115Folders = computed<Cloud115FolderItem[]>(() => {
  const cid = active115Cid.value
  if (cid == null) return []
  return cloud115ChildrenByCid.value[String(cid)] ?? []
})
const cloud115SummaryText = computed(
  () => selected115LabelText.value || '未选择，将使用默认离线目录',
)

function normalizeFolderPath(value: string): string {
  const raw = String(value ?? '').trim()
  if (!raw) return ''
  const normalized = raw.replace(/\/+/g, '/')
  return normalized.startsWith('/') ? normalized : `/${normalized}`
}

function parseDirectoryCid(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const cid = Number(value)
  if (!Number.isFinite(cid) || cid <= 0) return null
  return cid
}

function makeProviderRow(provider: SearchProvider): ProviderRow {
  providerRowSeq += 1
  return { id: `provider-${providerRowSeq}`, name: provider.name, url: provider.url }
}

function cloneProviderRows(providers: SearchProvider[]): ProviderRow[] {
  return providers.map((p) => makeProviderRow({ name: p.name, url: p.url }))
}

function clearProviderAdvanced(): void {
  expandedProviderIds.value = new Set()
}

function isProviderAdvanced(row: ProviderRow): boolean {
  return expandedProviderIds.value.has(row.id)
}

function toggleProviderAdvanced(id: string): void {
  const next = new Set(expandedProviderIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedProviderIds.value = next
}

function addProviderRow(): void {
  providerRows.value = [...providerRows.value, makeProviderRow({ name: '', url: '' })]
}

function removeProviderRow(id: string): void {
  providerRows.value = providerRows.value.filter((row) => row.id !== id)
  const next = new Set(expandedProviderIds.value)
  next.delete(id)
  expandedProviderIds.value = next
}

function restoreDefaultProviders(): void {
  providerRows.value = cloneProviderRows(
    DEFAULT_SEARCH_PROVIDERS.map((p) => ({ name: p.name, url: p.url })),
  )
  clearProviderAdvanced()
}

function toSearchProviderRows(): SearchProvider[] {
  return providerRows.value.map((row) => ({ name: row.name, url: row.url }))
}

function resetCloud115Tree(): void {
  cloud115Roots.value = []
  cloud115RootsLoaded.value = false
  cloud115RootsLoading.value = false
  cloud115FoldersLoadingCid.value = null
  cloud115Error.value = ''
  cloud115Path.value = []
  cloud115ChildrenByCid.value = {}
}

function fillForm(): void {
  const s = (store.settings ?? {}) as SettingsView
  const defaults = s.defaults ?? {}
  const loadedTarget = String(defaults.target ?? '115').toLowerCase()
  target.value = loadedTarget === 'cd2' ? 'cd2' : '115'
  selected115Cid.value = parseDirectoryCid(defaults.directory_cid_115)
  // 兼容旧 settings 快照中的 save_path_115，只用于展示；保存统一走 directory_* 新合同。
  selected115Label.value = String(
    defaults.directory_label_115 ??
      defaults.save_path_115 ??
      (target.value === '115' ? (defaults.save_path ?? '') : ''),
  ).trim()
  if (selected115Label.value && selected115Cid.value === null) {
    selected115Label.value = normalizeFolderPath(selected115Label.value)
  }
  notifyEnabled.value = s.notify_enabled !== false
  providerRows.value = cloneProviderRows(
    store.searchProviders.map((p) => ({ name: p.name, url: p.url })),
  )
  clearProviderAdvanced()
  resetCloud115Tree()
}

function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}

function normalizeCloud115Root(raw: Cloud115DownpathItem): Cloud115DownpathItem | null {
  const cid = Number(raw.cid)
  const name = String(raw.name ?? '').trim()
  if (!Number.isFinite(cid) || cid <= 0 || !name) return null
  return { cid, name, selected: raw.selected === true }
}

function normalizeCloud115Folder(raw: Cloud115FolderItem): Cloud115FolderItem | null {
  const cid = Number(raw.cid)
  const name = String(raw.name ?? '').trim()
  if (!Number.isFinite(cid) || cid <= 0 || !name) return null
  return { cid, name }
}

function buildCloud115Path(parts: Cloud115PathPart[]): string {
  if (!parts.length) return ''
  return `/${parts.map((part) => part.name).join('/')}`
}

async function loadCloud115Roots(force = false): Promise<void> {
  if (cloud115RootsLoading.value) return
  if (cloud115RootsLoaded.value && !force) return
  cloud115RootsLoading.value = true
  cloud115Error.value = ''
  try {
    const data = await api.sources.cloud115Downpaths()
    cloud115Roots.value = (data.folders ?? [])
      .map((item) => normalizeCloud115Root(item))
      .filter((item): item is Cloud115DownpathItem => item !== null)
    cloud115RootsLoaded.value = true
  } catch (err) {
    const msg = describeError(err)
    cloud115Error.value = msg
    toast.error(`加载 115 目录失败：${msg}`)
  } finally {
    cloud115RootsLoading.value = false
  }
}

async function ensureCloud115Children(cid: number): Promise<void> {
  const key = String(cid)
  if (Object.prototype.hasOwnProperty.call(cloud115ChildrenByCid.value, key)) return
  cloud115FoldersLoadingCid.value = cid
  cloud115Error.value = ''
  try {
    const data = await api.sources.cloud115Folders(cid)
    cloud115ChildrenByCid.value = {
      ...cloud115ChildrenByCid.value,
      [key]: (data.folders ?? [])
        .map((item) => normalizeCloud115Folder(item))
        .filter((item): item is Cloud115FolderItem => item !== null),
    }
  } catch (err) {
    const msg = describeError(err)
    cloud115Error.value = msg
    toast.error(`加载 115 子目录失败：${msg}`)
  } finally {
    if (cloud115FoldersLoadingCid.value === cid) cloud115FoldersLoadingCid.value = null
  }
}

async function selectCloud115Root(root: Cloud115DownpathItem): Promise<void> {
  const part = { cid: Number(root.cid), name: String(root.name) }
  cloud115Path.value = [part]
  selected115Cid.value = part.cid
  selected115Label.value = buildCloud115Path(cloud115Path.value)
  await ensureCloud115Children(part.cid)
}

async function selectCloud115Folder(folder: Cloud115FolderItem): Promise<void> {
  const part = { cid: Number(folder.cid), name: String(folder.name) }
  cloud115Path.value = [...cloud115Path.value, part]
  selected115Cid.value = part.cid
  selected115Label.value = buildCloud115Path(cloud115Path.value)
  await ensureCloud115Children(part.cid)
}

async function selectCloud115Crumb(index: number): Promise<void> {
  cloud115Path.value = cloud115Path.value.slice(0, index + 1)
  const tail = cloud115Path.value[cloud115Path.value.length - 1]
  selected115Cid.value = tail ? tail.cid : null
  selected115Label.value = buildCloud115Path(cloud115Path.value)
  const cid = active115Cid.value
  if (cid != null) await ensureCloud115Children(cid)
}

function clearCloud115Selection(): void {
  cloud115Path.value = []
  selected115Cid.value = null
  selected115Label.value = ''
}

async function loadSettings(): Promise<void> {
  loading.value = true
  try {
    await store.loadSettings()
    fillForm()
    if (target.value === '115') await loadCloud115Roots(true)
  } catch (err) {
    toast.error(`加载设置失败：${describeError(err)}`)
  } finally {
    loading.value = false
  }
}

watch(
  () => props.open,
  (v) => {
    if (v) void loadSettings()
  },
  { immediate: true },
)

watch(target, (value) => {
  if (props.open && value === '115') void loadCloud115Roots()
})

async function onSave(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    const searchProviders = normalizeSearchProviders(toSearchProviderRows())
    const res = await store.saveSettingsPatch({
      target: target.value,
      directory_cid_115: selected115Cid.value,
      directory_label_115: selected115LabelText.value,
      notify_enabled: notifyEnabled.value,
      searchProviders,
    })
    if (!res.ok) {
      toast.error(`保存失败：${res.detail ?? '未知错误'}`)
      return
    }
    fillForm()
    toast.success('设置已保存')
    emit('close')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Modal :open="open" id="settingsModal" title="设置" feature="crawler" @close="emit('close')">
    <div class="form-divider">默认投递目标</div>
    <div class="form-group">
      <div class="radio-group">
        <label class="radio-option">
          <input type="radio" v-model="target" value="115" />
          <span>115 网盘</span>
        </label>
        <label class="radio-option">
          <input type="radio" v-model="target" value="cd2" />
          <span>CloudDrive2</span>
        </label>
      </div>
    </div>

    <div v-if="target === '115'" class="form-group" data-test="crawler-115-tree">
      <label class="form-label">115 默认离线目录</label>
      <div
        class="crawler115-summary"
        :class="{ empty: !selected115LabelText }"
        data-test="crawler-115-selected-path"
      >
        <Icon name="home" :size="15" />
        <span>{{ cloud115SummaryText }}</span>
        <button
          v-if="selected115LabelText"
          type="button"
          class="btn btn-secondary crawler115-clear"
          data-test="crawler-115-clear"
          @click="clearCloud115Selection"
        >
          清除选择
        </button>
      </div>
      <p class="form-hint">
        根目录来自 115 离线下载路径，点击目录后按 cid 懒加载 folders 子目录；未选择时使用 115
        默认离线目录。
      </p>
      <p v-if="cloud115Error" class="form-hint error-text" data-test="crawler-115-error">
        {{ cloud115Error }}
      </p>
      <div class="crawler115-tree-box">
        <p v-if="cloud115RootsLoading" class="form-hint">正在加载 115 目录…</p>
        <div v-else-if="cloud115Roots.length" class="crawler115-root-grid">
          <button
            v-for="root in cloud115Roots"
            :key="root.cid"
            type="button"
            class="crawler115-node"
            :class="{ active: cloud115Path[0]?.cid === root.cid }"
            data-test="crawler-115-root"
            @click="selectCloud115Root(root)"
          >
            <Icon name="home" :size="14" />
            <span class="crawler115-node-name">{{ root.name }}</span>
            <span v-if="root.selected" class="crawler115-badge">默认</span>
          </button>
        </div>
        <p v-else-if="cloud115RootsLoaded" class="form-hint">暂无可选 115 离线目录。</p>

        <div v-if="cloud115Path.length" class="crawler115-branch">
          <div class="crawler115-crumbs" aria-label="已选 115 路径">
            <button
              v-for="(part, index) in cloud115Path"
              :key="part.cid"
              type="button"
              class="crawler115-crumb"
              @click="selectCloud115Crumb(index)"
            >
              {{ part.name }}
            </button>
          </div>
          <p v-if="cloud115FoldersLoadingCid === active115Cid" class="form-hint">正在加载子目录…</p>
          <div v-else-if="active115Folders.length" class="crawler115-folder-list">
            <button
              v-for="folder in active115Folders"
              :key="folder.cid"
              type="button"
              class="crawler115-node child"
              data-test="crawler-115-folder"
              @click="selectCloud115Folder(folder)"
            >
              <Icon name="layers" :size="14" />
              <span class="crawler115-node-name">{{ folder.name }}</span>
            </button>
          </div>
          <p v-else class="form-hint">当前目录没有下级文件夹，可直接保存此目录。</p>
        </div>
      </div>
    </div>

    <div v-else class="form-group" data-test="crawler-cd2-summary">
      <label class="form-label">CloudDrive2 默认目录</label>
      <div class="crawler115-summary readonly">
        <Icon name="layers" :size="15" />
        <span>由配置页 → CloudDrive2 统一管理</span>
      </div>
      <p class="form-hint">
        CloudDrive2 连接与保存路径在「配置页 → CloudDrive2」统一管理，此处只保留默认投递目标。
      </p>
    </div>

    <div class="form-group">
      <label class="radio-option">
        <input v-model="notifyEnabled" type="checkbox" />
        <span>开启投递结果通知</span>
      </label>
    </div>

    <div class="form-divider">外部搜索站点</div>
    <div class="form-group">
      <p class="form-hint">
        默认只显示搜索图标与站点名称。URL 模板含且仅含一个 %s，占位 URL 请在「高级编辑」中修改。
      </p>
      <div
        v-for="row in providerRows"
        :key="row.id"
        class="search-provider-row"
        data-test="search-provider-row"
      >
        <div class="search-provider-main">
          <span class="search-provider-icon" data-test="search-provider-icon" aria-hidden="true">
            <Icon name="search" :size="14" />
          </span>
          <input
            v-model="row.name"
            class="form-input search-provider-name"
            type="text"
            placeholder="名称"
            data-test="search-provider-name"
          />
          <button
            class="btn btn-secondary search-provider-advanced-toggle"
            type="button"
            :aria-expanded="isProviderAdvanced(row) ? 'true' : 'false'"
            data-test="search-provider-advanced-toggle"
            @click="toggleProviderAdvanced(row.id)"
          >
            {{ isProviderAdvanced(row) ? '收起高级' : '高级编辑' }}
          </button>
          <button
            class="btn btn-secondary search-provider-remove"
            type="button"
            aria-label="删除站点"
            data-test="search-provider-remove"
            @click="removeProviderRow(row.id)"
          >
            删除
          </button>
        </div>
        <div v-if="isProviderAdvanced(row)" class="search-provider-advanced">
          <label class="form-label search-provider-url-label" :for="`searchProviderUrl-${row.id}`"
            >URL 模板</label
          >
          <input
            :id="`searchProviderUrl-${row.id}`"
            v-model="row.url"
            class="form-input search-provider-url"
            type="text"
            placeholder="https://example.com/search/%s"
            data-test="search-provider-url"
          />
        </div>
      </div>
      <div class="search-provider-actions">
        <button
          class="btn btn-secondary"
          type="button"
          data-test="search-provider-add"
          @click="addProviderRow"
        >
          + 添加站点
        </button>
        <button
          class="btn btn-secondary"
          type="button"
          data-test="search-provider-restore"
          @click="restoreDefaultProviders"
        >
          恢复默认
        </button>
      </div>
    </div>

    <template #footer>
      <button class="btn btn-secondary" type="button" @click="emit('close')">取消</button>
      <button class="btn btn-primary" type="button" :disabled="saving || loading" @click="onSave">
        {{ saving ? '保存中…' : '保存' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
/* 设置弹层分组标题分隔线私有样式（从 crawler.css forms 段迁入，去 .legacy-page-crawler 前缀）。
   .modal/.form-* 等容器与原子仍由 crawler.css 全局提供（多组件共享）。 */
.form-divider {
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--accent-text);
  text-transform: uppercase;
  letter-spacing: 1.5px;
  margin: 22px 0 14px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}
.form-divider:first-child {
  margin-top: 0;
}
.crawler115-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm, 10px);
  background: var(--surface-2);
  color: var(--text);
}
.crawler115-summary.empty,
.crawler115-summary.readonly {
  color: var(--muted);
}
.crawler115-summary > span {
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.crawler115-clear {
  flex: 0 0 auto;
  height: 28px;
  padding-inline: 10px;
  font-size: var(--fs-xs);
}
.crawler115-tree-box {
  margin-top: 10px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm, 10px);
  background: rgba(255, 255, 255, 0.025);
}
.crawler115-root-grid,
.crawler115-folder-list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 8px;
}
.crawler115-node {
  min-width: 0;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 36px;
  padding: 8px 10px;
  border-radius: var(--radius-sm, 10px);
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition:
    border-color var(--motion-fast, 0.15s) var(--easing, ease),
    background var(--motion-fast, 0.15s) var(--easing, ease);
}
.crawler115-node:hover,
.crawler115-node.active {
  border-color: color-mix(in srgb, var(--accent) 50%, var(--border));
  background: var(--accent-soft);
}
.crawler115-node.child {
  background: rgba(255, 255, 255, 0.035);
}
.crawler115-node-name {
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.crawler115-badge {
  flex: 0 0 auto;
  padding: 1px 6px;
  border-radius: var(--radius-pill, 999px);
  font-size: var(--fs-xs);
  color: var(--accent-text);
  background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 36%, var(--border));
}
.crawler115-branch {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--border);
}
.crawler115-crumbs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}
.crawler115-crumb {
  display: inline-flex;
  align-items: center;
  min-height: 26px;
  padding: 4px 8px;
  border-radius: var(--radius-pill, 999px);
  border: 1px solid var(--border);
  color: var(--accent-text);
  background: var(--accent-soft);
  font-size: var(--fs-xs);
  cursor: pointer;
}
.error-text {
  color: var(--state-error, #ef4444);
}
.search-provider-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 8px;
  padding: 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm, 10px);
  background: rgba(255, 255, 255, 0.025);
}
.search-provider-main {
  display: flex;
  gap: 8px;
  align-items: center;
}
.search-provider-icon {
  flex: 0 0 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-pill, 999px);
  color: var(--accent-text);
  background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 28%, var(--border));
}
.search-provider-name {
  flex: 1 1 auto;
  min-width: 0;
}
.search-provider-advanced-toggle,
.search-provider-remove {
  flex: 0 0 auto;
}
.search-provider-advanced {
  padding-left: 36px;
}
.search-provider-url-label {
  margin-bottom: 6px;
}
.search-provider-actions {
  display: flex;
  gap: 8px;
}
@media (max-width: 720px) {
  .search-provider-main {
    flex-wrap: wrap;
  }
  .search-provider-name {
    flex: 1 1 calc(100% - 36px);
  }
  .search-provider-advanced {
    padding-left: 0;
  }
  .crawler115-root-grid,
  .crawler115-folder-list {
    grid-template-columns: 1fr;
  }
}
</style>
