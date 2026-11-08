<script setup lang="ts">
// features/rapid/components/RapidNewTransferDrawer.vue —— 新建转存：粘贴分享链接 → 读取 → 选文件或整目录 → 转存到 115
// 链接一粘贴就显示认出的网盘（rapidView.providerFromShareUrl，只做展示，真正识别以后端为准）。
// 保存位置暂时仍填 115 目录 ID（目录选择器在后续批次）；使用 115 网盘配置页保存的 Cookie。
// 关上抽屉不清空：可以接着从同一个分享里再选别的文件提交。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import Icon from '@/components/Icon.vue'
import { useRapidApi } from '../api'
import type { RapidShareEntry, RapidShareSelectionInput, RapidShareSelectionReceipt } from '../types'
import { formatBytes, providerLabel } from '../utils'
import { providerFromShareUrl, SHARE_HOSTS } from '../rapidView'

defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; submitted: [receipt: RapidShareSelectionReceipt] }>()
const api = useRapidApi()

const SHARE_ROOT = { name: '分享根目录', cid: '0' }
// 支持哪些网盘，与链接识别同一张域名表（rapid-view.test.ts 校验它与后端一致）
const supported = Object.keys(SHARE_HOSTS).map(providerLabel).join('、')
const rawUrl = ref('')
const password = ref('')
const targetCid = ref('0')
const entries = ref<RapidShareEntry[]>([])
const selected = ref<string[]>([])
const path = ref<Array<{ name: string; cid: string }>>([SHARE_ROOT])
const loaded = ref(false)
const loading = ref(false)
const submitting = ref(false)
const error = ref('')
const message = ref('')
let controller: AbortController | null = null
let disposed = false
const current = computed(() => path.value[path.value.length - 1])
const busy = computed(() => loading.value || submitting.value)
const source = computed(() => {
  const provider = providerFromShareUrl(rawUrl.value)
  return provider ? providerLabel(provider) : ''
})
const pickedFiles = computed(() => entries.value.filter((e) => !e.is_dir && selected.value.includes(e.ref)))
const pickedBytes = computed(() => pickedFiles.value.reduce((n, e) => n + (Number(e.size) || 0), 0))

watch([rawUrl, password], () => {
  controller?.abort()
  controller = null
  loading.value = false
  loaded.value = false
  entries.value = []
  selected.value = []
  path.value = [SHARE_ROOT]
  error.value = ''
  message.value = ''
})
function sourceInput() {
  return {
    raw_url: rawUrl.value.trim(),
    ...(password.value.trim() ? { password: password.value.trim() } : {}),
  }
}
async function list(nextPath = [SHARE_ROOT]): Promise<void> {
  if (submitting.value || disposed) return
  if (!rawUrl.value.trim()) {
    error.value = '请填写分享链接'
    return
  }
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api.shares.list({ ...sourceInput(), cid: nextPath[nextPath.length - 1].cid }, request.signal)
    if (controller !== request || disposed) return
    entries.value = result.entries
    path.value = nextPath
    selected.value = []
    loaded.value = true
  } catch {
    if (controller === request && !disposed) error.value = '分享读取失败，请检查链接、提取码与来源配置后重试'
  } finally {
    if (controller === request) {
      loading.value = false
      controller = null
    }
  }
}
function enter(entry: RapidShareEntry): void {
  void list([...path.value, { name: entry.name, cid: entry.ref }])
}
function parent(): void {
  void list(path.value.slice(0, -1))
}
async function submit(directory?: RapidShareEntry): Promise<void> {
  if (busy.value || !loaded.value || disposed) return
  error.value = ''
  message.value = ''
  if (!/^\d+$/.test(targetCid.value.trim())) {
    error.value = '目标目录 ID 必须是数字'
    return
  }
  const refs = directory ? [directory.ref] : pickedFiles.value.map((e) => e.ref)
  if (!refs.length) {
    error.value = '请先选择文件'
    return
  }
  const input: RapidShareSelectionInput = {
    ...sourceInput(),
    refs,
    target_cid: targetCid.value.trim(),
    target_type: '115_normal',
    ...(directory ? { directory: true } : {}),
  }
  submitting.value = true
  try {
    const receipt = await api.shares.selection(input)
    if (disposed) return
    selected.value = []
    message.value = Array.isArray(receipt)
      ? `已提交 ${receipt.length} 个文件 · 请在任务列表查看进度`
      : '目录任务已提交 · 请在任务列表查看进度'
    emit('submitted', receipt)
  } catch {
    if (!disposed) error.value = '提交失败，请检查来源和 115 账号配置后重试'
  } finally {
    submitting.value = false
  }
}

const VIDEO = /\.(mkv|mp4|avi|mov|m4v|ts|m2ts|iso|rmvb|webm|wmv|flv)$/i
const IMAGE = /\.(jpe?g|png|webp|gif|bmp)$/i
function fileIcon(name: string): string {
  if (VIDEO.test(name)) return 'film'
  return IMAGE.test(name) ? 'image' : 'book'
}

onBeforeUnmount(() => {
  disposed = true
  controller?.abort()
  controller = null
  password.value = ''
})
</script>

<template>
  <Drawer :open="open" width="600px" mobile="fullscreen" :dismissible="!submitting" :lock-scroll="false" @close="emit('close')">
    <template #hero="{ titleId }">
      <div class="nt-hero">
        <span class="nt-icon" aria-hidden="true"><Icon name="link" :size="18" /></span>
        <div class="nt-hero-text">
          <h2 :id="titleId">新建转存</h2>
          <p class="nt-meta">从网盘分享链接，把文件秒传到 115；没有秒传命中的会自动改为上传。</p>
        </div>
      </div>
    </template>

    <form class="nt-fields" data-test="list-share" @submit.prevent="list()">
      <label class="nt-field is-url">
        <span>分享链接</span>
        <span class="nt-input">
          <input v-model="rawUrl" name="raw_url" placeholder="粘贴分享链接" autocomplete="off" spellcheck="false" :disabled="submitting" />
          <span v-if="source" class="nt-source m-tag">{{ source }}</span>
        </span>
      </label>
      <label class="nt-field is-code">
        <span>提取码</span>
        <span class="nt-input"><input v-model="password" name="password" type="password" placeholder="可选" autocomplete="off" :disabled="submitting" /></span>
      </label>
      <button class="m-btn m-btn-glass nt-read" type="submit" :disabled="busy">{{ loading ? '读取中…' : '读取' }}</button>
    </form>

    <p v-if="error" class="nt-error" role="alert"><Icon name="alert" :size="14" />{{ error }}</p>
    <p v-if="message" class="nt-message" role="status"><Icon name="check" :size="14" />{{ message }}</p>

    <div v-if="loaded" class="nt-browser" :aria-busy="busy">
      <div class="nt-crumb">
        <button v-if="path.length > 1" type="button" class="m-btn m-btn-ghost m-btn-sm nt-up" data-test="parent-directory" :disabled="busy" @click="parent"><Icon name="chevronLeft" :size="14" />返回上级</button>
        <Icon name="folder" :size="15" />
        <b>{{ current.name }}</b>
        <span class="m-num">{{ entries.length }} 项</span>
      </div>
      <ul v-if="entries.length" class="nt-list">
        <li v-for="entry in entries" :key="entry.ref" :data-ref="entry.ref" :class="{ 'is-dir': entry.is_dir, 'is-on': !entry.is_dir && selected.includes(entry.ref) }">
          <template v-if="entry.is_dir">
            <button type="button" class="nt-dir" data-test="enter-directory" :disabled="busy" :aria-label="`打开目录 ${entry.name}`" @click="enter(entry)">
              <Icon name="folder" :size="15" />
              <span class="nt-name">{{ entry.name }}</span>
              <Icon class="nt-go" name="chevronRight" :size="14" />
            </button>
            <button type="button" class="m-btn m-btn-ghost m-btn-sm" data-test="submit-directory" :disabled="busy" :title="`转存整个目录 ${entry.name}`" @click="submit(entry)">整目录转存</button>
          </template>
          <label v-else class="nt-file">
            <input v-model="selected" type="checkbox" class="nt-check" :value="entry.ref" :disabled="busy" />
            <Icon :name="fileIcon(entry.name)" :size="15" />
            <span class="nt-name" :title="entry.name">{{ entry.name }}</span>
            <span class="nt-size m-num">{{ formatBytes(entry.size) }}</span>
          </label>
        </li>
      </ul>
      <p v-else class="nt-empty">当前目录没有文件</p>
    </div>
    <p v-else-if="!loading" class="nt-hint">支持{{ supported }}的分享链接。读取后可以勾选文件，或者把整个目录转存。</p>

    <h3 class="nt-section">保存到</h3>
    <label class="nt-target">
      <Icon name="folder" :size="16" />
      <span class="nt-target-label">115 目录 ID</span>
      <input v-model="targetCid" name="target_cid" inputmode="numeric" autocomplete="off" :disabled="busy" />
    </label>
    <p class="nt-target-hint">0 是 115 根目录。使用 115 网盘配置页保存的 Cookie。</p>

    <template #footer>
      <div class="nt-foot">
        <span class="nt-sum">
          <template v-if="pickedFiles.length">已选 <b class="m-num">{{ pickedFiles.length }}</b> 个文件 · {{ formatBytes(pickedBytes) }}</template>
          <template v-else-if="loaded">勾选要转存的文件，目录可以整个转存</template>
          <template v-else>先粘贴分享链接并读取</template>
        </span>
        <button type="button" class="m-btn m-btn-primary" data-test="submit-files" :disabled="busy || !pickedFiles.length" @click="submit()">{{ submitting ? '提交中…' : '转存所选文件' }}</button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
.nt-hero {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 22px 56px 18px 22px;
}
.nt-icon {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  box-shadow: 0 0 18px -6px var(--accent);
}
.nt-hero-text {
  min-width: 0;
}
.nt-hero h2 {
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--m-text);
}
.nt-meta {
  margin-top: 4px;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--m-text-2);
}
.nt-fields {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}
.nt-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  font-size: 12px;
  color: var(--m-text-3);
}
.nt-field.is-url {
  flex: 1;
}
.nt-field.is-code {
  width: 120px;
}
.nt-input {
  height: 38px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 6px 0 12px;
  border-radius: 10px;
  background: var(--m-fill-1);
  border: 1px solid var(--m-line-2);
  transition: border-color var(--motion-fast) var(--easing);
}
.nt-input:focus-within {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--m-line-2));
}
.nt-input input {
  flex: 1;
  min-width: 0;
  height: 100%;
  padding: 0;
  font-size: var(--fs-base);
  color: var(--m-text);
  background: none;
  border: 0;
  outline: 0;
}
.nt-input input::placeholder {
  color: var(--m-text-3);
}
.nt-source {
  flex-shrink: 0;
  height: 24px;
}
.nt-read {
  flex-shrink: 0;
}
.nt-error,
.nt-message {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 14px;
  font-size: var(--fs-sm);
}
.nt-error {
  color: var(--state-error);
}
.nt-message {
  color: var(--state-success);
}
.nt-hint,
.nt-empty,
.nt-target-hint {
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--m-text-3);
}
.nt-hint {
  margin-top: 18px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  border: 1px dashed var(--m-line-2);
}
.nt-empty {
  padding: 18px 12px;
  text-align: center;
  border: 1px solid var(--m-line);
  border-radius: 12px;
}
.nt-crumb {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 20px 0 8px;
  font-size: var(--fs-base);
  color: var(--m-text-3);
}
.nt-crumb b {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-weight: 600;
  color: var(--m-text);
}
.nt-crumb .m-num {
  flex-shrink: 0;
  font-size: 12px;
}
.nt-up {
  margin-right: 2px;
}
.nt-list {
  list-style: none;
  margin: 0;
  padding: 0;
  border: 1px solid var(--m-line);
  border-radius: 12px;
  overflow: hidden;
}
.nt-list > li {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 42px;
  padding: 0 12px;
  font-size: 12.5px;
  color: var(--m-text-2);
  transition: background var(--motion-fast) var(--easing);
}
.nt-list > li + li {
  border-top: 1px solid var(--m-line);
}
.nt-list > li:hover,
.nt-list > li.is-on {
  background: var(--m-fill-1);
}
.nt-list > li.is-on {
  color: var(--m-text);
}
.nt-dir,
.nt-file {
  flex: 1;
  min-width: 0;
  min-height: 42px;
  display: flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
}
/* 目录行让出勾选框的位置，图标与文件行对齐 */
.nt-dir {
  padding: 0 0 0 26px;
  font: inherit;
  text-align: left;
  color: inherit;
  background: none;
  border: 0;
}
.nt-dir:hover {
  color: var(--m-text);
}
.nt-dir:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
  border-radius: 6px;
}
.nt-dir > svg,
.nt-file > svg {
  flex-shrink: 0;
  color: var(--m-text-3);
}
.nt-name {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.nt-file .nt-name {
  flex: 1;
}
.nt-dir > .nt-go {
  opacity: 0.6;
}
.nt-size {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--m-text-3);
}
.nt-check {
  appearance: none;
  -webkit-appearance: none;
  position: relative;
  flex-shrink: 0;
  width: 16px;
  height: 16px;
  margin: 0;
  border-radius: 5px;
  border: 1.5px solid var(--m-line-2);
  background: none;
  cursor: pointer;
  transition:
    background var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing);
}
.nt-check:hover {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--m-line-2));
}
.nt-check:checked {
  border-color: transparent;
  background: linear-gradient(135deg, var(--accent-2), var(--accent));
}
.nt-check:checked::after {
  content: '';
  position: absolute;
  left: 4px;
  top: 1px;
  width: 4px;
  height: 8px;
  border: solid var(--text-on-accent);
  border-width: 0 2px 2px 0;
  transform: rotate(45deg);
}
.nt-check:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.nt-check:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.nt-section {
  margin: 24px 0 10px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-2);
}
.nt-target {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 12px;
  height: 44px;
  border-radius: 12px;
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  font-size: var(--fs-base);
  color: var(--m-text-2);
}
.nt-target:focus-within {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--m-line-2));
}
.nt-target > svg {
  flex-shrink: 0;
  color: var(--m-loc-115);
}
.nt-target-label {
  flex-shrink: 0;
}
.nt-target input {
  flex: 1;
  min-width: 0;
  height: 100%;
  padding: 0;
  font-size: var(--fs-base);
  font-variant-numeric: tabular-nums;
  color: var(--m-text);
  text-align: right;
  background: none;
  border: 0;
  outline: 0;
}
.nt-target-hint {
  margin-top: 8px;
}
.nt-foot {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.nt-sum {
  flex: 1;
  min-width: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.nt-sum b {
  margin: 0 3px;
  font-size: 18px;
  font-weight: 600;
  color: var(--m-text);
}
@media (max-width: 768px) {
  .nt-fields {
    flex-wrap: wrap;
  }
  .nt-field.is-url {
    flex: 1 1 100%;
  }
  .nt-field.is-code {
    flex: 1;
    width: auto;
  }
}
</style>
