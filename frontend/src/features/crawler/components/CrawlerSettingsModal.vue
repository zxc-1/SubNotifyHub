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
  MAX_SEARCH_PROVIDERS,
  normalizeSearchProviders,
  searchProviderProblem,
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

// 保存时 normalizeSearchProviders 会丢掉不合法 / 重名 / 超出上限的行；这里先把原因摆出来，
// 填了一半的站点不再悄悄消失。整行留空视为没填，保存时照常略过。
const saveAttempted = ref(false)
const providerProblems = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  const seen = new Set<string>()
  for (const row of providerRows.value) {
    if (!row.name.trim() && !row.url.trim()) continue
    const problem = searchProviderProblem(row)
    const key = row.name.trim().toLowerCase()
    if (problem) out[row.id] = problem
    else if (seen.has(key)) out[row.id] = '和上面的站点重名'
    seen.add(key)
  }
  return out
})
const providerLimitReached = computed(() => providerRows.value.length >= MAX_SEARCH_PROVIDERS)

function providerProblem(row: ProviderRow): string {
  return saveAttempted.value ? (providerProblems.value[row.id] ?? '') : ''
}

// 首字母徽标的色相按站点名取，同名站点颜色固定
function providerHue(row: ProviderRow): number {
  let h = 0
  for (const ch of row.name.trim().toLowerCase()) h = (h * 31 + ch.charCodeAt(0)) % 360
  return h
}

function providerHost(row: ProviderRow): string {
  try {
    return new URL(row.url.trim()).host
  } catch {
    return ''
  }
}

function addProviderRow(): void {
  if (providerLimitReached.value) return
  const row = makeProviderRow({ name: '', url: '' })
  providerRows.value = [...providerRows.value, row]
  // 新行要填 URL，直接展开高级编辑
  expandedProviderIds.value = new Set([...expandedProviderIds.value, row.id])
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
  saveAttempted.value = false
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
  saveAttempted.value = true
  const badIds = Object.keys(providerProblems.value)
  if (badIds.length) {
    expandedProviderIds.value = new Set([...expandedProviderIds.value, ...badIds])
    toast.error(`有 ${badIds.length} 个搜索站点没填对，改好再保存`)
    return
  }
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
  <Modal :open="open" id="settingsModal" title="设置" feature="crawler" max-width="640px" fit-content @close="emit('close')">
    <section class="st-group">
      <header class="st-group-head">
        <h4>默认投递目标</h4>
        <p>海报详情里点「投递」默认送到这里</p>
      </header>
      <div class="st-targets" role="radiogroup" aria-label="默认投递目标">
        <label class="st-target is-115" :class="{ 'is-on': target === '115' }" data-test="settings-target">
          <input v-model="target" type="radio" name="crawlerTarget" value="115" />
          <span class="st-target-mark" aria-hidden="true">115</span>
          <span class="st-target-text">
            <span class="st-target-name">115 网盘</span>
            <span class="st-target-desc">离线下载到下面选的目录</span>
          </span>
          <span class="st-target-check" aria-hidden="true"><Icon name="check" :size="12" /></span>
        </label>
        <label class="st-target is-cd2" :class="{ 'is-on': target === 'cd2' }" data-test="settings-target">
          <input v-model="target" type="radio" name="crawlerTarget" value="cd2" />
          <span class="st-target-mark" aria-hidden="true">CD2</span>
          <span class="st-target-text">
            <span class="st-target-name">CloudDrive2</span>
            <span class="st-target-desc">按配置页里的连接和保存路径</span>
          </span>
          <span class="st-target-check" aria-hidden="true"><Icon name="check" :size="12" /></span>
        </label>
      </div>

      <div v-if="target === '115'" class="st-panel" data-test="crawler-115-tree">
        <div class="st-path" :class="{ 'is-empty': !selected115LabelText }" data-test="crawler-115-selected-path">
          <Icon name="home" :size="14" />
          <span class="st-path-text">{{ cloud115SummaryText }}</span>
          <button v-if="selected115LabelText" type="button" class="st-link" data-test="crawler-115-clear" @click="clearCloud115Selection">
            清除
          </button>
        </div>
        <nav v-if="cloud115Path.length" class="st-crumbs" aria-label="已选 115 路径">
          <button type="button" class="st-crumb" @click="clearCloud115Selection">离线根目录</button>
          <template v-for="(part, index) in cloud115Path" :key="part.cid">
            <span class="st-crumb-sep" aria-hidden="true">/</span>
            <button type="button" class="st-crumb" :class="{ 'is-current': index === cloud115Path.length - 1 }" @click="selectCloud115Crumb(index)">
              {{ part.name }}
            </button>
          </template>
        </nav>
        <p v-if="cloud115Error" class="st-error" data-test="crawler-115-error">{{ cloud115Error }}</p>
        <div class="st-folders">
          <div v-if="cloud115RootsLoading || (cloud115Path.length && cloud115FoldersLoadingCid === active115Cid)" class="st-skeleton" aria-busy="true">
            <i></i><i></i><i></i>
          </div>
          <template v-else-if="!cloud115Path.length">
            <button
              v-for="root in cloud115Roots"
              :key="root.cid"
              type="button"
              class="st-folder"
              data-test="crawler-115-root"
              @click="selectCloud115Root(root)"
            >
              <span class="st-folder-ico" aria-hidden="true"><Icon name="home" :size="13" /></span>
              <span class="st-folder-name">{{ root.name }}</span>
              <span v-if="root.selected" class="st-badge">115 默认</span>
              <Icon class="st-folder-go" name="caret" :size="12" />
            </button>
            <p v-if="cloud115RootsLoaded && !cloud115Roots.length" class="st-folders-empty">115 账号里没有可选的离线目录</p>
          </template>
          <template v-else>
            <button
              v-for="folder in active115Folders"
              :key="folder.cid"
              type="button"
              class="st-folder"
              data-test="crawler-115-folder"
              @click="selectCloud115Folder(folder)"
            >
              <span class="st-folder-ico" aria-hidden="true"><Icon name="layers" :size="13" /></span>
              <span class="st-folder-name">{{ folder.name }}</span>
              <Icon class="st-folder-go" name="caret" :size="12" />
            </button>
            <p v-if="!active115Folders.length" class="st-folders-empty">这个目录下没有子文件夹，保存就用它</p>
          </template>
        </div>
      </div>
      <div v-else class="st-panel st-note" data-test="crawler-cd2-summary">
        <Icon name="layers" :size="15" />
        <span>连接和保存路径在「配置页 → CloudDrive2」里设置</span>
      </div>
    </section>
    <section class="st-group">
      <label class="st-switch-row" data-test="settings-notify">
        <span class="st-switch-text">
          <span class="st-switch-name">投递结果通知</span>
          <span class="st-switch-desc">投递成功或失败时推送一条通知</span>
        </span>
        <input v-model="notifyEnabled" type="checkbox" role="switch" />
        <span class="st-switch" aria-hidden="true"></span>
      </label>
    </section>

    <section class="st-group">
      <header class="st-group-head">
        <h4>外部搜索站点</h4>
        <p>详情页「在其他站点查找」用这里的列表，URL 里的 %s 会换成番号</p>
        <button type="button" class="st-link" data-test="search-provider-restore" @click="restoreDefaultProviders">恢复默认</button>
      </header>
      <div class="st-providers">
        <div
          v-for="row in providerRows"
          :key="row.id"
          class="st-provider"
          :class="{ 'is-open': isProviderAdvanced(row), 'is-bad': providerProblem(row) }"
          data-test="search-provider-row"
        >
          <div class="st-provider-main">
            <span class="st-provider-ico" data-test="search-provider-icon" aria-hidden="true" :style="{ '--h': providerHue(row) }">
              {{ (row.name.trim()[0] ?? '?').toUpperCase() }}
            </span>
            <input v-model="row.name" class="st-provider-name" type="text" placeholder="站点名称" aria-label="站点名称" data-test="search-provider-name" />
            <span class="st-provider-host">{{ providerHost(row) || '未填 URL' }}</span>
            <button
              type="button"
              class="st-icon-btn"
              :aria-expanded="isProviderAdvanced(row) ? 'true' : 'false'"
              :aria-label="isProviderAdvanced(row) ? '收起 URL 模板' : '编辑 URL 模板'"
              :title="isProviderAdvanced(row) ? '收起' : '编辑 URL 模板'"
              data-test="search-provider-advanced-toggle"
              @click="toggleProviderAdvanced(row.id)"
            >
              <Icon name="edit" :size="13" />
            </button>
            <button type="button" class="st-icon-btn is-danger" aria-label="删除站点" title="删除" data-test="search-provider-remove" @click="removeProviderRow(row.id)">
              <Icon name="trash" :size="13" />
            </button>
          </div>
          <div v-if="isProviderAdvanced(row)" class="st-provider-url">
            <input
              :id="`searchProviderUrl-${row.id}`"
              v-model="row.url"
              type="text"
              placeholder="https://example.com/search/%s"
              aria-label="URL 模板"
              data-test="search-provider-url"
            />
          </div>
          <p v-if="providerProblem(row)" class="st-provider-bad" data-test="search-provider-invalid">{{ providerProblem(row) }}</p>
        </div>
        <button type="button" class="st-add" :disabled="providerLimitReached" data-test="search-provider-add" @click="addProviderRow">
          <Icon name="plus" :size="13" />{{ providerLimitReached ? `最多 ${MAX_SEARCH_PROVIDERS} 个站点` : '添加站点' }}
        </button>
      </div>
    </section>

    <template #footer>
      <button class="btn btn-secondary" type="button" @click="emit('close')">取消</button>
      <button class="btn btn-primary" type="button" :disabled="saving || loading" @click="onSave">
        {{ saving ? '保存中…' : '保存' }}
      </button>
    </template>
  </Modal>
</template>

<style src="../crawler-sheet.css"></style>

<style scoped>
/* 设置类弹窗要克制：分组靠留白分开，不画通栏分隔线；状态色只落在描边、圆点和开关上 */
.st-group + .st-group {
  margin-top: 26px;
}
.st-group-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  column-gap: 10px;
  row-gap: 2px;
  margin-bottom: 12px;
}
.st-group-head h4 {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.st-group-head p {
  flex: 1 1 220px;
  font-size: 12px;
  color: var(--text-faint);
}
.st-group-head .st-link {
  margin-left: auto;
}
.st-link {
  padding: 3px 8px;
  border-radius: 8px;
  font-size: 12px;
  color: var(--muted);
  background: transparent;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.st-link:hover {
  color: var(--text);
  background: var(--sheet-field);
}
/* 投递目标：两张卡二选一，选中卡描品牌色边 + 角落色晕 */
.st-targets {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.st-target {
  --c: #3b82f6;
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px;
  border-radius: 14px;
  cursor: pointer;
  user-select: none;
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
  transition:
    box-shadow var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.st-target.is-cd2 {
  --c: #14b8a6;
}
.st-target input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.st-target:hover {
  box-shadow: inset 0 0 0 1px var(--sheet-line-strong);
}
.st-target.is-on {
  background:
    radial-gradient(200px 90px at 0% 0%, color-mix(in srgb, var(--c) 18%, transparent), transparent 75%),
    var(--sheet-surface);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 60%, transparent);
}
.st-target:focus-within {
  outline: 2px solid color-mix(in srgb, var(--c) 70%, transparent);
  outline-offset: 2px;
}
.st-target-mark {
  width: 38px;
  height: 38px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 11px;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: #fff;
  background: linear-gradient(140deg, color-mix(in srgb, var(--c) 90%, #fff), color-mix(in srgb, var(--c) 80%, #000));
  box-shadow: 0 8px 20px -10px var(--c);
}
.st-target-text {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.st-target-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.st-target-desc {
  font-size: 12px;
  color: var(--text-faint);
}
.st-target-check {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 18px;
  height: 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  color: #fff;
  background: var(--c);
  opacity: 0;
  transform: scale(0.6);
  transition:
    opacity var(--motion-fast) var(--easing),
    transform var(--motion-fast) var(--easing);
}
.st-target.is-on .st-target-check {
  opacity: 1;
  transform: none;
}
/* 115 目录：路径条 + 面包屑 + 文件夹列表，像一个缩小的文件浏览器 */
.st-panel {
  margin-top: 10px;
  padding: 12px;
  border-radius: 14px;
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.st-path {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 6px 0 12px;
  border-radius: 10px;
  color: var(--text);
  background: var(--sheet-field);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.st-path-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px;
}
.st-path.is-empty {
  color: var(--text-faint);
}
.st-path.is-empty .st-path-text {
  font-family: inherit;
}
.st-crumbs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px;
  margin-top: 10px;
  font-size: 12px;
}
.st-crumb {
  padding: 3px 7px;
  border-radius: 7px;
  color: var(--muted);
  background: transparent;
}
.st-crumb:hover {
  color: var(--text);
  background: var(--sheet-field);
}
.st-crumb.is-current {
  color: var(--text);
  font-weight: 600;
}
.st-crumb-sep {
  color: var(--text-faint);
}
.st-error {
  margin-top: 8px;
  font-size: 12px;
  color: #fb7185;
}
.st-folders {
  margin-top: 8px;
  max-height: 220px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.st-folder {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 10px;
  border-radius: 10px;
  text-align: left;
  color: var(--text);
  background: transparent;
  transition: background var(--motion-fast) var(--easing);
}
.st-folder:hover {
  background: var(--sheet-field);
}
.st-folder-ico {
  width: 26px;
  height: 26px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  color: #60a5fa;
  background: color-mix(in srgb, #60a5fa 14%, transparent);
}
.st-folder-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}
.st-folder-go {
  flex: none;
  color: var(--text-faint);
  transform: rotate(-90deg);
}
.st-badge {
  flex: none;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11px;
  color: #93c5fd;
  background: color-mix(in srgb, #60a5fa 16%, transparent);
}
.st-folders-empty {
  padding: 12px 10px;
  font-size: 12px;
  color: var(--text-faint);
}
.st-skeleton {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 4px 0;
}
.st-skeleton i {
  height: 34px;
  border-radius: 10px;
  background: linear-gradient(90deg, var(--sheet-field), var(--sheet-line), var(--sheet-field));
  background-size: 200% 100%;
  animation: st-shimmer 1.2s linear infinite;
}
@keyframes st-shimmer {
  to {
    background-position: -200% 0;
  }
}
.st-note {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--muted);
}
.st-note :deep(svg) {
  flex: none;
  margin-top: 3px;
  color: #2dd4bf;
}
/* 通知：一整行是开关，开启时轨道是强调色渐变并发光 */
.st-switch-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 14px 16px;
  border-radius: 14px;
  cursor: pointer;
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.st-switch-text {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.st-switch-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.st-switch-desc {
  font-size: 12px;
  color: var(--text-faint);
}
.st-switch-row input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.st-switch {
  position: relative;
  width: 42px;
  height: 24px;
  flex: none;
  border-radius: 999px;
  background: var(--sheet-line-strong);
  transition: background var(--motion-fast) var(--easing);
}
.st-switch::after {
  content: '';
  position: absolute;
  top: 3px;
  left: 3px;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.35);
  transition: transform var(--motion-fast) var(--easing);
}
.st-switch-row input:checked + .st-switch {
  background: linear-gradient(90deg, var(--accent), var(--accent-2, #ffb347));
  box-shadow: 0 0 14px -2px color-mix(in srgb, var(--accent) 70%, transparent);
}
.st-switch-row input:checked + .st-switch::after {
  transform: translateX(18px);
}
.st-switch-row input:focus-visible + .st-switch {
  outline: 2px solid color-mix(in srgb, var(--accent) 70%, transparent);
  outline-offset: 2px;
}
/* 搜索站点：一行一个站点，首字母徽标 + 名称 + 域名，URL 模板收在编辑里 */
.st-providers {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.st-provider {
  border-radius: 12px;
  background: var(--sheet-surface);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.st-provider.is-open {
  box-shadow: inset 0 0 0 1px var(--sheet-line-strong);
}
.st-provider.is-bad {
  box-shadow: inset 0 0 0 1px color-mix(in srgb, #f59e0b 55%, transparent);
}
.st-provider-main {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 8px 7px 10px;
}
.st-provider-ico {
  --h: 24;
  width: 28px;
  height: 28px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 700;
  color: hsl(var(--h) 85% 72%);
  background: hsl(var(--h) 70% 50% / 0.16);
}
.st-provider-name {
  flex: 0 1 150px;
  min-width: 0;
  height: 30px;
  padding: 0 8px;
  border: 0;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 500;
  color: var(--text);
  background: transparent;
}
.st-provider-name:hover {
  background: var(--sheet-field);
}
.st-provider-name:focus {
  outline: none;
  background: var(--sheet-field);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 60%, transparent);
}
.st-provider-host {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--text-faint);
}
.st-icon-btn {
  width: 30px;
  height: 30px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  color: var(--muted);
  background: transparent;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.st-icon-btn:hover,
.st-icon-btn[aria-expanded='true'] {
  color: var(--text);
  background: var(--sheet-field);
}
.st-icon-btn.is-danger:hover {
  color: #fb7185;
  background: color-mix(in srgb, #fb7185 12%, transparent);
}
.st-provider-url {
  padding: 0 10px 10px 48px;
}
.st-provider-url input {
  width: 100%;
  height: 36px;
  padding: 0 12px;
  border: 0;
  border-radius: 9px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--text);
  background: var(--sheet-field);
  box-shadow: inset 0 0 0 1px var(--sheet-line);
}
.st-provider-url input:focus {
  outline: none;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 70%, transparent);
}
.st-provider-bad {
  padding: 0 10px 9px 48px;
  font-size: 12px;
  color: #fbbf24;
}
.st-add {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 40px;
  border-radius: 12px;
  font-size: 13px;
  color: var(--muted);
  background: transparent;
  box-shadow: inset 0 0 0 1px var(--sheet-line);
  border: 1px dashed transparent;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.st-add:hover:not(:disabled) {
  color: var(--text);
  background: var(--sheet-surface);
}
.st-add:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
:root[data-theme='light'] .st-provider-ico {
  color: hsl(var(--h) 70% 38%);
  background: hsl(var(--h) 80% 50% / 0.12);
}
:root[data-theme='light'] .st-badge {
  color: #1d4ed8;
}
@media (max-width: 767px) {
  .st-targets {
    grid-template-columns: minmax(0, 1fr);
  }
  .st-provider-host {
    display: none;
  }
  .st-provider-name {
    flex: 1;
  }
  .st-provider-url,
  .st-provider-bad {
    padding-left: 10px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .st-skeleton i {
    animation: none;
  }
}
</style>
