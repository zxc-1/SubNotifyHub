<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRapidApi } from '../api'
import type {
  RapidShareEntry,
  RapidShareSelectionInput,
  RapidShareSelectionReceipt,
} from '../types'
import { formatBytes } from '../utils'

const emit = defineEmits<{ submitted: [receipt: RapidShareSelectionReceipt] }>()
const api = useRapidApi()
const rawUrl = ref('')
const password = ref('')
const targetCid = ref('0')
const entries = ref<RapidShareEntry[]>([])
const selected = ref<string[]>([])
const path = ref<Array<{ name: string; cid: string }>>([{ name: '分享根目录', cid: '0' }])
const loaded = ref(false)
const loading = ref(false)
const submitting = ref(false)
const error = ref('')
const message = ref('')
let controller: AbortController | null = null
let disposed = false
const current = computed(() => path.value[path.value.length - 1])
const busy = computed(() => loading.value || submitting.value)

watch([rawUrl, password], () => {
  controller?.abort()
  controller = null
  loading.value = false
  loaded.value = false
  entries.value = []
  selected.value = []
  path.value = [{ name: '分享根目录', cid: '0' }]
  error.value = ''
  message.value = ''
})
function sourceInput() {
  return {
    raw_url: rawUrl.value.trim(),
    ...(password.value.trim() ? { password: password.value.trim() } : {}),
  }
}
async function list(nextPath = [{ name: '分享根目录', cid: '0' }]): Promise<void> {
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
    const result = await api.shares.list(
      { ...sourceInput(), cid: nextPath[nextPath.length - 1].cid },
      request.signal,
    )
    if (controller !== request || disposed) return
    entries.value = result.entries
    path.value = nextPath
    selected.value = []
    loaded.value = true
  } catch {
    if (controller === request && !disposed)
      error.value = '分享读取失败，请检查链接、提取码与来源配置后重试'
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
  const refs = directory
    ? [directory.ref]
    : selected.value.filter((ref) =>
        entries.value.some((entry) => entry.ref === ref && !entry.is_dir),
      )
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
onBeforeUnmount(() => {
  disposed = true
  controller?.abort()
  controller = null
  password.value = ''
})
</script>

<template>
  <details class="rapid-share-selection">
    <summary>分享转存到 115</summary>
    <form class="rapid-share-fields" data-test="list-share" @submit.prevent="list()">
      <label class="rapid-share-url"
        ><span>分享链接</span
        ><input
          v-model="rawUrl"
          name="raw_url"
          class="form-input"
          placeholder="粘贴分享链接"
          :disabled="submitting"
      /></label>
      <label
        ><span>提取码（可选）</span
        ><input
          v-model="password"
          name="password"
          type="password"
          class="form-input"
          autocomplete="off"
          :disabled="submitting"
      /></label>
      <label
        ><span>115 目标目录 ID</span
        ><input
          v-model="targetCid"
          name="target_cid"
          class="form-input"
          inputmode="numeric"
          :disabled="busy"
      /></label>
      <button class="btn btn-secondary btn-sm" type="submit" :disabled="busy">
        {{ loading ? '读取中…' : '浏览分享' }}
      </button>
    </form>
    <p class="rapid-share-note">
      默认目标为 115 根目录（0），使用 115 网盘配置页保存的 Cookie。可选择文件或提交整个目录。
    </p>
    <p v-if="error" class="rapid-share-error" role="alert">{{ error }}</p>
    <p v-if="message" class="rapid-share-message" role="status">{{ message }}</p>
    <div v-if="loaded" class="rapid-share-browser" :aria-busy="busy">
      <div class="rapid-share-nav">
        <button
          v-if="path.length > 1"
          type="button"
          class="btn btn-ghost btn-sm"
          data-test="parent-directory"
          :disabled="busy"
          @click="parent"
        >
          返回上级
        </button>
        <span>{{ current.name }}</span>
      </div>
      <ul class="rapid-share-entries">
        <li v-for="entry in entries" :key="entry.ref" :data-ref="entry.ref">
          <template v-if="entry.is_dir">
            <button
              type="button"
              class="btn btn-ghost btn-sm rapid-share-name"
              data-test="enter-directory"
              :disabled="busy"
              :aria-label="`打开目录 ${entry.name}`"
              @click="enter(entry)"
            >
              {{ entry.name }} /
            </button>
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              data-test="submit-directory"
              :disabled="busy"
              :aria-label="`转存整个目录 ${entry.name}`"
              @click="submit(entry)"
            >
              整目录转存
            </button>
          </template>
          <template v-else>
            <label class="rapid-share-file"
              ><input
                v-model="selected"
                type="checkbox"
                :value="entry.ref"
                :disabled="busy"
              /><span>{{ entry.name }}</span></label
            >
            <span class="rapid-share-size">{{ formatBytes(entry.size) }}</span>
          </template>
        </li>
      </ul>
      <p v-if="!entries.length" class="rapid-share-note">当前目录没有文件</p>
      <div class="rapid-share-footer">
        <span>已选择 {{ selected.length }} 个文件</span>
        <button
          type="button"
          class="btn btn-primary btn-sm"
          data-test="submit-files"
          :disabled="busy || !selected.length"
          @click="submit()"
        >
          {{ submitting ? '提交中…' : '转存所选文件' }}
        </button>
      </div>
    </div>
  </details>
</template>

<style scoped>
.rapid-share-selection {
  margin: 16px 0;
  padding: 16px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--text);
}
.rapid-share-selection > summary {
  cursor: pointer;
  font-weight: 600;
}
.rapid-share-fields {
  display: flex;
  gap: 12px;
  align-items: end;
  flex-wrap: wrap;
  margin-top: 14px;
}
.rapid-share-fields label {
  display: grid;
  gap: 6px;
  flex: 1 1 140px;
  min-width: 0;
  font-size: var(--fs-sm, 0.85rem);
}
.rapid-share-fields .rapid-share-url {
  flex: 3 1 280px;
}
.rapid-share-fields input {
  width: 100%;
  min-width: 0;
  height: 38px;
  padding: 0 12px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  color: var(--text);
  font: inherit;
}
.rapid-share-fields input:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-share-fields input::placeholder {
  color: var(--faint);
}
.rapid-share-note,
.rapid-share-nav,
.rapid-share-footer {
  font-size: var(--fs-sm, 0.85rem);
  color: var(--muted);
}
.rapid-share-note {
  line-height: 1.6;
}
.rapid-share-nav,
.rapid-share-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.rapid-share-nav span {
  overflow-wrap: anywhere;
}
.rapid-share-entries {
  list-style: none;
  margin: 12px 0;
  padding: 0;
  max-height: 360px;
  overflow: auto;
}
.rapid-share-entries li {
  display: flex;
  gap: 12px;
  align-items: center;
  padding: 10px 0;
  border-bottom: 1px solid var(--border);
}
.rapid-share-file {
  display: flex;
  align-items: center;
  flex: 1;
  min-width: 0;
  gap: 10px;
  cursor: pointer;
}
.rapid-share-file span,
.rapid-share-name {
  overflow-wrap: anywhere;
  white-space: normal;
  text-align: left;
}
.rapid-share-name {
  flex: 1;
  min-width: 0;
}
.rapid-share-size {
  white-space: nowrap;
  color: var(--muted);
  font-size: var(--fs-sm, 0.85rem);
}
.rapid-share-error {
  color: var(--state-error);
}
.rapid-share-message {
  color: var(--state-success);
}
summary:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
}
@media (max-width: 480px) {
  .rapid-share-fields label,
  .rapid-share-fields .rapid-share-url {
    flex-basis: 100%;
  }
}
</style>
