<script setup lang="ts">
// features/rapid/components/RapidCreateTaskModal.vue —— 新建秒传任务表单
// 表单化创建 OpenList 路径 / OpenList 目录 / 分享链接转存任务，提交到 /api/netdisk-rapid/tasks。
// dialog 外框复用通用 Modal.vue（role=dialog + 可访问名）。

import { computed, reactive, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import type { SourceType, TargetType } from '../types'

const props = defineProps<{ open: boolean; submitting?: boolean }>()
const emit = defineEmits<{ close: []; submit: [payload: Record<string, unknown>] }>()

interface FormState {
  sourceType: SourceType
  path: string
  rawUrl: string
  password: string
  shareId: string
  entryPath: string
  targetType: TargetType
  targetCid: string
  allowHybridHash: boolean
  hybridMaxBytes: string
  allowUploadFallback: boolean
  recursive: boolean
}

function blankForm(): FormState {
  return {
    sourceType: 'openlist_path',
    path: '',
    rawUrl: '',
    password: '',
    shareId: '',
    entryPath: '',
    targetType: '115_normal',
    targetCid: '0',
    allowHybridHash: false,
    hybridMaxBytes: '',
    allowUploadFallback: false,
    recursive: false,
  }
}

const form = reactive<FormState>(blankForm())
const error = reactive({ source: '', targetCid: '' })

watch(
  () => props.open,
  (open) => {
    if (!open) return
    Object.assign(form, blankForm())
    error.source = ''
    error.targetCid = ''
  },
)

const isOpenListPath = computed(
  () => form.sourceType === 'openlist_path' || form.sourceType === 'openlist_directory',
)
const isShare = computed(() => form.sourceType === 'share_url')
const isOpenListShare = computed(() => form.sourceType === 'openlist_share')

const submitLabel = computed(() => (props.submitting ? '创建中…' : '创建任务'))

function validate(): boolean {
  error.source = ''
  error.targetCid = ''
  let ok = true
  if (isOpenListPath.value && !form.path.trim()) {
    error.source = '请输入 OpenList 路径'
    ok = false
  }
  if (isShare.value && !form.rawUrl.trim()) {
    error.source = '请输入分享链接'
    ok = false
  }
  if (isOpenListShare.value && (!form.shareId.trim() || !form.entryPath.trim())) {
    error.source = '请输入分享 ID 与目标条目路径'
    ok = false
  }
  if (!form.targetCid.trim()) {
    error.targetCid = '请输入 115 目标目录 CID'
    ok = false
  }
  return ok
}

function buildPayload(): Record<string, unknown> {
  const payload: Record<string, unknown> = {
    source_type: form.sourceType,
    target_type: form.targetType,
    target_cid: form.targetCid.trim(),
    allow_hybrid_hash: form.allowHybridHash,
    allow_upload_fallback: form.allowUploadFallback,
  }
  if (isOpenListPath.value) {
    payload.path = form.path.trim()
    if (form.sourceType === 'openlist_directory') payload.recursive = form.recursive
  }
  if (isShare.value) {
    payload.raw_url = form.rawUrl.trim()
    if (form.password.trim()) payload.password = form.password.trim()
  }
  if (isOpenListShare.value) {
    payload.share_id = form.shareId.trim()
    payload.entry_path = form.entryPath.trim()
  }
  if (form.allowHybridHash && form.hybridMaxBytes.trim()) {
    const n = Number(form.hybridMaxBytes.trim())
    if (Number.isFinite(n) && n >= 0) payload.hybrid_max_bytes = Math.trunc(n)
  }
  return payload
}

function onSubmit(): void {
  if (props.submitting) return
  if (!validate()) return
  emit('submit', buildPayload())
}
</script>

<template>
  <Modal :open="open" title="新建转存任务" size="md" @close="emit('close')">
    <form class="rapid-create-form" @submit.prevent="onSubmit">
      <div class="form-group">
        <label class="form-label" for="rapidSourceType">来源类型</label>
        <select id="rapidSourceType" v-model="form.sourceType" class="form-select">
          <option value="openlist_path">OpenList 路径</option>
          <option value="openlist_directory">OpenList 目录</option>
          <option value="openlist_share">OpenList 分享</option>
          <option value="share_url">分享链接</option>
        </select>
      </div>

      <div v-if="isOpenListPath" class="form-group">
        <label class="form-label" for="rapidPath">OpenList 路径</label>
        <input
          id="rapidPath"
          v-model="form.path"
          type="text"
          class="form-input"
          :class="{ 'is-invalid': error.source }"
          placeholder="/夸克网盘/电影/example.mkv"
          autocomplete="off"
        />
      </div>

      <div v-if="form.sourceType === 'openlist_directory'" class="form-group">
        <label class="checkbox-option">
          <input v-model="form.recursive" type="checkbox" />
          <span>递归子目录</span>
        </label>
      </div>

      <template v-if="isShare">
        <div class="form-group">
          <label class="form-label" for="rapidRawUrl">分享链接</label>
          <input
            id="rapidRawUrl"
            v-model="form.rawUrl"
            type="url"
            class="form-input"
            :class="{ 'is-invalid': error.source }"
            placeholder="https://..."
            autocomplete="off"
          />
        </div>
        <div class="form-group">
          <label class="form-label" for="rapidPassword">分享密码（可选）</label>
          <input
            id="rapidPassword"
            v-model="form.password"
            type="text"
            class="form-input"
            autocomplete="off"
          />
        </div>
      </template>

      <template v-if="isOpenListShare">
        <div class="form-group">
          <label class="form-label" for="rapidShareId">分享 ID</label>
          <input
            id="rapidShareId"
            v-model="form.shareId"
            type="text"
            class="form-input"
            :class="{ 'is-invalid': error.source }"
            autocomplete="off"
          />
        </div>
        <div class="form-group">
          <label class="form-label" for="rapidEntryPath">目标条目路径</label>
          <input
            id="rapidEntryPath"
            v-model="form.entryPath"
            type="text"
            class="form-input"
            :class="{ 'is-invalid': error.source }"
            autocomplete="off"
          />
        </div>
      </template>

      <div v-if="error.source" class="form-error" role="alert">{{ error.source }}</div>

      <div class="form-group">
        <label class="form-label" for="rapidTargetType">目标平台</label>
        <select id="rapidTargetType" v-model="form.targetType" class="form-select">
          <option value="115_normal">115（普通）</option>
          <option value="115_open">115（开放）</option>
        </select>
      </div>

      <div class="form-group">
        <label class="form-label" for="rapidTargetCid">115 目标目录 CID</label>
        <input
          id="rapidTargetCid"
          v-model="form.targetCid"
          type="text"
          class="form-input"
          :class="{ 'is-invalid': error.targetCid }"
          inputmode="numeric"
          autocomplete="off"
        />
        <div v-if="error.targetCid" class="form-error" role="alert">{{ error.targetCid }}</div>
      </div>

      <fieldset class="form-fieldset">
        <legend class="form-label">高级</legend>
        <label class="checkbox-option">
          <input v-model="form.allowHybridHash" type="checkbox" />
          <span>允许混合哈希（小文件本地补算）</span>
        </label>
        <div v-if="form.allowHybridHash" class="form-group">
          <label class="form-label" for="rapidHybridMax">混合哈希上限（字节，可选）</label>
          <input
            id="rapidHybridMax"
            v-model="form.hybridMaxBytes"
            type="text"
            class="form-input"
            inputmode="numeric"
            autocomplete="off"
          />
        </div>
        <label class="checkbox-option">
          <input v-model="form.allowUploadFallback" type="checkbox" />
          <span>秒传未命中时允许上传兜底</span>
        </label>
      </fieldset>
    </form>

    <template #footer>
      <button type="button" class="btn btn-secondary" @click="emit('close')">取消</button>
      <button
        type="button"
        class="btn btn-primary"
        :disabled="submitting"
        :aria-busy="submitting ? 'true' : undefined"
        @click="onSubmit"
      >
        {{ submitLabel }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.rapid-create-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}
.form-fieldset {
  border: 1px solid var(--divider);
  border-radius: var(--radius-md);
  padding: var(--space-3) var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}
.form-fieldset legend.form-label {
  padding: 0 var(--space-2);
}
.checkbox-option {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
}
.form-error {
  font-size: var(--fs-sm);
  color: var(--state-error);
  line-height: 1.4;
}
</style>
