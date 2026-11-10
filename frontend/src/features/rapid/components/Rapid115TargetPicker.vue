<script setup lang="ts">
// features/rapid/components/Rapid115TargetPicker.vue —— 新建转存的保存位置：浏览 115 目录挑一个文件夹
// 目录列表走去重的 /sources/115/folders，和 Rapid 的 115 目标读同一个 CLOUD115_COOKIE。
// 读不出目录（没配 Cookie、115 风控）时可以直接填目录 ID；进子目录失败时停在原来的位置。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import { ApiError } from '@/api/errors'
import { useRapidApi, type Rapid115Folder } from '../api'

const props = withDefaults(defineProps<{ modelValue: string; disabled?: boolean }>(), { disabled: false })
const emit = defineEmits<{ 'update:modelValue': [cid: string] }>()
const api = useRapidApi()

const ROOT: Rapid115Folder = { cid: '0', name: '115 根目录' }
const value = ref(props.modelValue)
// 选中目录的完整路径；手填目录 ID 时不知道名字，为 null
const chosen = ref<Rapid115Folder[] | null>(props.modelValue === '0' ? [ROOT] : null)
const open = ref(false)
const browse = ref<Rapid115Folder[]>([ROOT])
const folders = ref<Rapid115Folder[]>([])
const nextOffset = ref<number | null>(null)
const loadedFor = ref<string | null>(null)
const loading = ref(false)
const error = ref('')
let pending: { path: Rapid115Folder[]; offset: number } | null = null
let controller: AbortController | null = null

const label = computed(() => {
  if (chosen.value) return chosen.value.length > 1 ? chosen.value.slice(1).map((p) => p.name).join(' / ') : ROOT.name
  return value.value.trim() ? `目录 ID ${value.value.trim()}` : '未选择'
})

watch(
  () => props.modelValue,
  (next) => {
    if (next === value.value) return
    value.value = next
    chosen.value = next === '0' ? [ROOT] : null
  },
)

function describe(err: unknown): string {
  const code = err instanceof ApiError ? err.code : undefined
  if (code === 'dedup.sources.cloud115_not_configured') return '还没配置 115 Cookie，请先到「配置 · 115 网盘」填写；也可以直接填目录 ID'
  if (code === 'dedup.sources.cloud115_temporary') return '115 暂时不响应，请稍后重试'
  return '读取 115 目录失败，可以稍后重试，或直接填目录 ID'
}

async function load(path: Rapid115Folder[], offset = 0): Promise<void> {
  controller?.abort()
  const request = new AbortController()
  controller = request
  pending = { path, offset }
  loading.value = true
  error.value = ''
  try {
    const result = await api.targets.cloud115Folders(path[path.length - 1].cid, { offset, signal: request.signal })
    if (controller !== request) return
    folders.value = offset ? [...folders.value, ...result.folders] : result.folders
    browse.value = path
    nextOffset.value = result.next_offset
    loadedFor.value = path[path.length - 1].cid
  } catch (err) {
    if (controller === request && !request.signal.aborted) error.value = describe(err)
  } finally {
    if (controller === request) {
      loading.value = false
      controller = null
    }
  }
}

function toggle(): void {
  open.value = !open.value
  if (!open.value) return
  const start = chosen.value ? [...chosen.value] : browse.value
  if (loadedFor.value !== start[start.length - 1].cid) void load(start)
}
function enter(folder: Rapid115Folder): void {
  void load([...browse.value, folder])
}
function crumb(index: number): void {
  void load(browse.value.slice(0, index + 1))
}
function more(): void {
  if (nextOffset.value != null) void load(browse.value, nextOffset.value)
}
function retry(): void {
  if (pending) void load(pending.path, pending.offset)
}
function pick(): void {
  const cid = browse.value[browse.value.length - 1].cid
  chosen.value = [...browse.value]
  value.value = cid
  emit('update:modelValue', cid)
  open.value = false
}
function onManual(event: Event): void {
  const next = (event.target as HTMLInputElement).value
  value.value = next
  chosen.value = next.trim() === '0' ? [ROOT] : null
  emit('update:modelValue', next)
}

onBeforeUnmount(() => {
  controller?.abort()
  controller = null
})
</script>

<template>
  <div class="tp" :class="{ 'is-open': open }">
    <div class="tp-row">
      <Icon name="folder" :size="16" />
      <span class="tp-path" data-test="target-path" :title="label">{{ label }}</span>
      <button type="button" class="m-btn m-btn-ghost m-btn-sm" data-test="toggle-target" :aria-expanded="open" :disabled="disabled" @click="toggle">{{ open ? '收起' : '选择目录' }}</button>
    </div>

    <div v-if="open" class="tp-browser" :aria-busy="loading">
      <div class="tp-crumbs" aria-label="正在浏览的 115 目录">
        <button v-for="(part, index) in browse" :key="part.cid" type="button" class="tp-crumb" :disabled="disabled || loading || index === browse.length - 1" @click="crumb(index)">{{ part.name }}</button>
      </div>
      <p v-if="error" class="tp-error" role="alert">
        <Icon name="alert" :size="14" />
        <span>{{ error }}</span>
        <button type="button" class="tp-retry" :disabled="loading" @click="retry">重试</button>
      </p>
      <ul v-if="folders.length" class="tp-list">
        <li v-for="folder in folders" :key="folder.cid">
          <button type="button" class="tp-folder" data-test="target-folder" :disabled="disabled || loading" :aria-label="`打开目录 ${folder.name}`" @click="enter(folder)">
            <Icon name="folder" :size="15" />
            <span class="tp-name">{{ folder.name }}</span>
            <Icon class="tp-go" name="chevronRight" :size="14" />
          </button>
        </li>
      </ul>
      <p v-else-if="loading" class="tp-note">正在读取…</p>
      <p v-else-if="!error" class="tp-note">这里没有子文件夹，可以直接存到这里</p>
      <button v-if="nextOffset != null" type="button" class="m-btn m-btn-ghost m-btn-sm tp-more" data-test="more-folders" :disabled="disabled || loading" @click="more">加载更多</button>

      <div class="tp-foot">
        <label class="tp-manual">
          <span>或直接填目录 ID</span>
          <input :value="value" name="target_cid" inputmode="numeric" autocomplete="off" :disabled="disabled" @input="onManual" />
        </label>
        <button type="button" class="m-btn m-btn-primary m-btn-sm" data-test="pick-target" :disabled="disabled || loading" @click="pick">存到这里</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tp {
  border: 1px solid var(--m-line);
  border-radius: 12px;
  background: var(--m-fill-1);
  overflow: hidden;
}
.tp.is-open {
  border-color: color-mix(in srgb, var(--accent) 40%, var(--m-line-2));
}
.tp-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 44px;
  padding: 0 8px 0 12px;
  font-size: var(--fs-base);
  color: var(--m-text);
}
.tp-row > svg {
  flex-shrink: 0;
  color: var(--m-loc-115);
}
.tp-path {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.tp-browser {
  border-top: 1px solid var(--m-line);
  padding: 10px 12px 12px;
}
.tp-crumbs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 4px;
  margin-bottom: 8px;
  font-size: var(--fs-sm);
}
.tp-crumb {
  max-width: 180px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  padding: 2px 4px;
  font: inherit;
  color: var(--accent);
  background: none;
  border: 0;
  border-radius: 6px;
  cursor: pointer;
}
.tp-crumb + .tp-crumb::before {
  content: '/';
  margin-right: 6px;
  color: var(--m-text-3);
}
.tp-crumb:disabled {
  color: var(--m-text);
  font-weight: 600;
  cursor: default;
}
.tp-crumb:focus-visible,
.tp-folder:focus-visible,
.tp-retry:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.tp-error {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.tp-retry {
  flex-shrink: 0;
  margin-left: auto;
  padding: 2px 6px;
  font: inherit;
  color: var(--accent);
  background: none;
  border: 0;
  border-radius: 6px;
  cursor: pointer;
}
.tp-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 260px;
  overflow-y: auto;
  border: 1px solid var(--m-line);
  border-radius: 10px;
  background: var(--m-bg, transparent);
}
.tp-list > li + li {
  border-top: 1px solid var(--m-line);
}
.tp-folder {
  width: 100%;
  min-height: 40px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 12px;
  font: inherit;
  font-size: 12.5px;
  text-align: left;
  color: var(--m-text-2);
  background: none;
  border: 0;
  cursor: pointer;
  transition: background var(--motion-fast) var(--easing);
}
.tp-folder:hover:not(:disabled) {
  color: var(--m-text);
  background: var(--m-fill-1);
}
.tp-folder:disabled {
  cursor: default;
  opacity: 0.6;
}
.tp-folder > svg {
  flex-shrink: 0;
  color: var(--m-text-3);
}
.tp-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.tp-go {
  opacity: 0.6;
}
.tp-note {
  padding: 14px 12px;
  font-size: var(--fs-sm);
  text-align: center;
  color: var(--m-text-3);
  border: 1px dashed var(--m-line-2);
  border-radius: 10px;
}
.tp-more {
  margin-top: 8px;
}
.tp-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 12px;
}
.tp-manual {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--m-text-3);
}
.tp-manual input {
  width: 120px;
  min-width: 0;
  height: 30px;
  padding: 0 8px;
  font-size: var(--fs-sm);
  font-variant-numeric: tabular-nums;
  color: var(--m-text);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line-2);
  border-radius: 8px;
  outline: 0;
}
.tp-manual input:focus {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--m-line-2));
}
</style>
