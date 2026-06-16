<script setup lang="ts">
// components/AddSubModal.vue —— 添加订阅 modal
// 旧版蓝本：templates/pages/admin_hotlist.html #addSubModal + static/admin_hotlist/src/pages/builtins/addSubModal.js
// 区块：modal-overlay > modal.modal-md > modal-header/body/footer; form-group / form-input / form-error / form-fieldset / radio-option

import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useDialogA11y } from '@/composables/useDialogA11y'
import type { AddSubscriptionInput, AutoRules, SubscriptionFilters } from '../api'
import type { DeliveryPrefs } from '../utils'

interface Props {
  open: boolean
  prefChatId: number
  defaultRules: AutoRules
  prefs: DeliveryPrefs
}

const props = defineProps<Props>()
const emit = defineEmits<{
  close: []
  submit: [input: AddSubscriptionInput]
}>()

const dialogRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => props.open,
  container: dialogRef,
  onClose: () => emit('close'),
  lockScroll: false,
})

const URL_RE = /^https?:\/\/\S+$/i
const KEY_RE = /^[a-z0-9][a-z0-9_-]{2,63}$/i

const chatId = ref('')
const url = ref('')
const useDefaults = ref(true)
const policy = ref<'new_only' | 'paged'>('new_only')
const urlError = ref('')
const saving = ref(false)

function validateUrl(v: string): string {
  const t = v.trim()
  if (!t) return '请输入榜单链接或 Key'
  if (URL_RE.test(t)) return ''
  if (KEY_RE.test(t)) return ''
  return '链接需以 http(s):// 开头, 或为榜单 Key (例: movie_top250)'
}

watch(
  () => props.open,
  (v) => {
    if (typeof document !== 'undefined') {
      document.body.classList.toggle('modal-open', v)
    }
    if (!v) return
    chatId.value = props.prefChatId ? String(props.prefChatId) : ''
    url.value = ''
    urlError.value = ''
    useDefaults.value = true
    policy.value = props.prefs.sub_policy
  },
)

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.body.classList.remove('modal-open')
})

function onUrlBlur(): void {
  const msg = validateUrl(url.value)
  if (msg) urlError.value = msg
}
function onUrlInput(): void {
  if (urlError.value) {
    const msg = validateUrl(url.value)
    if (!msg) urlError.value = ''
  }
}

function onBackdrop(e: MouseEvent): void {
  if (e.target === e.currentTarget) emit('close')
}

function onSubmit(): void {
  const trimmed = url.value.trim()
  const err = validateUrl(trimmed)
  if (err) {
    urlError.value = err
    return
  }
  const cid = parseInt(chatId.value || '0', 10) || props.prefChatId
  if (!cid) {
    urlError.value = '缺少 Chat ID, 请先配置 TG_CHAT_ID'
    return
  }
  const filters: SubscriptionFilters | undefined =
    useDefaults.value && Object.keys(props.defaultRules || {}).length
      ? { auto_rules: props.defaultRules, notify_new_items: true }
      : undefined

  const input: AddSubscriptionInput = {
    chat_id: cid,
    url: trimmed,
    mode: props.prefs.mode,
    sub_policy: policy.value,
    backfill_first: policy.value === 'paged',
    filters,
  }
  saving.value = true
  try {
    emit('submit', input)
  } finally {
    saving.value = false
  }
}

const submitLabel = computed(() => (saving.value ? '添加中…' : '添加'))
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="legacy-page legacy-page-hotlist">
      <div
        class="modal-overlay open"
        id="addSubModal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="addSubTitle"
        @click="onBackdrop"
      >
        <div ref="dialogRef" class="modal modal-md" tabindex="-1">
          <div class="modal-header">
            <h2 id="addSubTitle">添加订阅</h2>
            <button type="button" class="modal-close" aria-label="关闭" @click="emit('close')">
              &times;
            </button>
          </div>
          <div class="modal-body">
            <div class="form-group" style="margin-bottom: 14px">
              <label class="form-label" for="addSubChatId">目标 Chat ID</label>
              <input
                type="text"
                id="addSubChatId"
                class="form-input"
                v-model="chatId"
                inputmode="numeric"
                autocomplete="off"
                placeholder="例如 123456789"
              />
            </div>
            <div class="form-group" style="margin-bottom: 14px">
              <label class="form-label" for="addSubUrl">
                榜单链接 / Key <span class="form-required" aria-hidden="true">*</span>
              </label>
              <input
                type="url"
                id="addSubUrl"
                class="form-input"
                :class="{ 'is-invalid': urlError }"
                v-model="url"
                placeholder="https://m.douban.com/subject_collection/..."
                autocomplete="off"
                inputmode="url"
                aria-required="true"
                aria-describedby="addSubUrlError"
                :aria-invalid="urlError ? 'true' : undefined"
                @blur="onUrlBlur"
                @input="onUrlInput"
              />
              <div
                class="form-error"
                id="addSubUrlError"
                role="alert"
                aria-live="polite"
                :hidden="!urlError"
              >
                {{ urlError }}
              </div>
            </div>
            <fieldset class="form-fieldset" style="margin-bottom: 14px">
              <legend class="form-label">订阅策略</legend>
              <div class="radio-group">
                <label class="radio-option">
                  <input type="radio" name="addPolicy" value="new_only" v-model="policy" />
                  <span>仅新增</span>
                </label>
                <label class="radio-option">
                  <input type="radio" name="addPolicy" value="paged" v-model="policy" />
                  <span>分页回溯</span>
                </label>
              </div>
            </fieldset>
            <div class="form-group">
              <label class="radio-option" style="display: inline-flex">
                <input type="checkbox" id="addSubUseDefaultRules" v-model="useDefaults" />
                <span>继承全局默认规则</span>
              </label>
            </div>
          </div>
          <div class="modal-footer">
            <button type="button" class="btn btn-secondary" @click="emit('close')">取消</button>
            <button type="button" class="btn btn-primary" :disabled="saving" @click="onSubmit">
              {{ submitLabel }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 新增订阅弹层表单私有样式（从 hotlist.css 迁入，去 .legacy-page-hotlist 前缀；全仓仅 AddSubModal 渲染）。
   .form-fieldset 内 .form-label/legend.form-label 后代覆盖；.form-input/.form-select 等共享原子留全局。 */
.form-fieldset {
  border: none;
  padding: 0;
  margin: 0;
  min-width: 0;
}
.form-fieldset .form-label,
.form-fieldset legend.form-label {
  display: block;
  margin-bottom: 8px;
  padding: 0;
} /* —— 必填星号 —— */
.form-required {
  color: var(--state-error);
  margin-left: 2px;
  font-weight: 700;
} /* —— 字段内错误 (inline validation) —— */
.form-error {
  margin-top: 6px;
  font-size: 12px;
  color: var(--state-error);
  line-height: 1.4;
  display: flex;
  align-items: center;
  gap: 6px;
}
.form-error::before {
  content: '!';
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  background: var(--state-error);
  color: #fff;
  border-radius: 50%;
  font-size: 10px;
  font-weight: 700;
  flex-shrink: 0;
}
</style>
