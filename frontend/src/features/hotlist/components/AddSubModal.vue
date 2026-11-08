<script setup lang="ts">
// features/hotlist/components/AddSubModal.vue —— 用豆瓣链接订阅内置榜单以外的片单
// 只发后端 /add 读的字段（chat_id / url / filters）；旧版的「订阅策略」「推送方式」后端不读，已去掉。
// 同一会话已订阅的榜单拦下不发：带 filters 的 upsert 会整份覆盖 filters_json，补抓进度和 Telegram 设的规则都会丢。
import { computed, ref, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import RuleTags from './RuleTags.vue'
import type { AddSubscriptionInput, AutoRules, Subscription } from '../api'
import { firstRunTop, newSubscriptionFilters, ruleTags } from '../hotlistView'

const props = withDefaults(
  defineProps<{
    open: boolean
    prefChatId: number
    defaultRules: AutoRules
    subs: Subscription[]
    submitting?: boolean
  }>(),
  { submitting: false },
)
const emit = defineEmits<{ close: []; submit: [input: AddSubscriptionInput] }>()

const URL_RE = /^https?:\/\/\S+$/i
const KEY_RE = /^[a-z0-9][a-z0-9_-]{2,63}$/i
// 与后端 extract_list_key 同一条规则：subject_collection 链接取路径里的 Key，其余原样作为 Key
const COLLECTION_RE = /\/subject_collection\/([0-9A-Za-z_-]+)/i

const chatId = ref('')
const url = ref('')
const useDefaults = ref(true)
const urlError = ref('')
const chatIdError = ref('')

const hasDefaults = computed(() => !!newSubscriptionFilters(props.defaultRules))
const copyDefaults = computed(() => hasDefaults.value && useDefaults.value)
const defaultTags = computed(() => ruleTags(props.defaultRules))
const firstRunN = computed(() => firstRunTop(copyDefaults.value ? props.defaultRules : {}))

watch(
  () => props.open,
  (open) => {
    if (!open) return
    chatId.value = props.prefChatId ? String(props.prefChatId) : ''
    url.value = ''
    urlError.value = ''
    chatIdError.value = ''
    useDefaults.value = true
  },
  { immediate: true },
)

const listKeyOf = (raw: string) => raw.match(COLLECTION_RE)?.[1] ?? raw

function validateUrl(v: string): string {
  if (!v) return '请输入豆瓣片单链接或榜单 Key'
  if (URL_RE.test(v) || KEY_RE.test(v)) return ''
  return '链接要以 http:// 或 https:// 开头，或者直接填榜单 Key（如 movie_top250）'
}

function parseChatId(raw: string): { id: number } | { error: string } {
  const v = raw.trim()
  if (!v) return props.prefChatId ? { id: props.prefChatId } : { error: '没有默认会话，请填写 Chat ID，或先在配置里设置 TG_CHAT_ID' }
  if (!/^-?\d+$/.test(v) || !Number.isSafeInteger(Number(v)) || Number(v) === 0) return { error: 'Chat ID 应为数字，群组以 -100 开头' }
  return { id: Number(v) }
}

function onUrlBlur(): void {
  const t = url.value.trim()
  if (t) urlError.value = validateUrl(t)
}
function onUrlInput(): void {
  if (urlError.value && !validateUrl(url.value.trim())) urlError.value = ''
}

function onSubmit(): void {
  if (props.submitting) return
  urlError.value = ''
  chatIdError.value = ''
  const trimmed = url.value.trim()
  const err = validateUrl(trimmed)
  if (err) {
    urlError.value = err
    focusInvalid('addSubUrl')
    return
  }
  const cid = parseChatId(chatId.value)
  if ('error' in cid) {
    chatIdError.value = cid.error
    focusInvalid('addSubChatId')
    return
  }
  const key = listKeyOf(trimmed)
  if (props.subs.some((s) => Number(s.chat_id) === cid.id && s.list_key === key)) {
    urlError.value = '这个会话已订阅这个榜单。要改规则，到「我的订阅」里点它的「编辑规则」'
    focusInvalid('addSubUrl')
    return
  }
  const filters = copyDefaults.value ? newSubscriptionFilters(props.defaultRules) : undefined
  emit('submit', filters ? { chat_id: cid.id, url: trimmed, filters } : { chat_id: cid.id, url: trimmed })
}

// 校验失败后把焦点移到首个出错字段
function focusInvalid(id: string): void {
  if (typeof document === 'undefined') return
  requestAnimationFrame(() => document.getElementById(id)?.focus())
}
</script>

<template>
  <Modal :open="open" id="addSubModal" title="用豆瓣链接订阅" :lock-scroll="false" @close="emit('close')">
    <div class="as-form">
      <div class="as-field">
        <label class="as-label" for="addSubUrl">豆瓣片单链接或榜单 Key</label>
        <input
          id="addSubUrl"
          v-model="url"
          type="url"
          class="m-input"
          inputmode="url"
          autocomplete="off"
          placeholder="https://m.douban.com/subject_collection/…"
          aria-required="true"
          :aria-invalid="urlError ? 'true' : undefined"
          aria-describedby="addSubUrlHint addSubUrlError"
          @blur="onUrlBlur"
          @input="onUrlInput"
        />
        <p id="addSubUrlHint" class="as-hint">在豆瓣 App 里分享片单，复制链接粘贴到这里；内置榜单直接在「发现榜单」里订阅。</p>
        <p id="addSubUrlError" class="as-error" role="alert" :hidden="!urlError">{{ urlError }}</p>
      </div>

      <div class="as-field">
        <label class="as-label" for="addSubChatId">Telegram 会话（Chat ID）</label>
        <input
          id="addSubChatId"
          v-model="chatId"
          type="text"
          class="m-input"
          autocomplete="off"
          :placeholder="prefChatId ? String(prefChatId) : '如 123456789'"
          :aria-invalid="chatIdError ? 'true' : undefined"
          aria-describedby="addSubChatIdHint addSubChatIdError"
        />
        <p id="addSubChatIdHint" class="as-hint">订阅记在这个会话名下，补抓的汇总也发到这里；默认是 TG_CHAT_ID。</p>
        <p id="addSubChatIdError" class="as-error" role="alert" :hidden="!chatIdError">{{ chatIdError }}</p>
      </div>

      <div class="as-defaults" :class="{ 'is-off': !copyDefaults }">
        <label class="as-check">
          <input
            id="addSubUseDefaultRules"
            type="checkbox"
            :checked="copyDefaults"
            :disabled="!hasDefaults"
            @change="useDefaults = ($event.target as HTMLInputElement).checked"
          />
          <span>{{ hasDefaults ? '复制一份默认规则' : '还没有设置默认规则' }}</span>
        </label>
        <RuleTags v-if="hasDefaults" :tags="defaultTags" />
        <p class="as-hint">{{ hasDefaults ? '复制的是现在的默认规则，之后再改默认规则不影响这个订阅。' : '在「新订阅默认规则」里设置后，新建的订阅会自动复制一份。' }}</p>
      </div>

      <p class="as-note">添加后，下次检查时榜单前 {{ firstRunN }} 名里现有的条目也会{{ copyDefaults ? '按规则建订阅' : '建订阅（不复制规则就不做筛选）' }}，不只是之后新上榜的。</p>
    </div>

    <template #footer>
      <button type="button" class="m-btn m-btn-ghost" @click="emit('close')">取消</button>
      <button type="button" class="m-btn m-btn-primary" :disabled="submitting" :aria-busy="submitting ? 'true' : undefined" @click="onSubmit">
        {{ submitting ? '添加中…' : '添加' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.as-form {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.as-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.as-label {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text);
}
.as-field .m-input {
  width: 100%;
}
.as-hint {
  font-size: var(--fs-xs);
  line-height: 1.55;
  color: var(--m-text-3);
}
.as-error {
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--state-error);
}
.as-defaults {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
}
.as-defaults.is-off :deep(.hl-rule-tags) {
  opacity: 0.45;
}
.as-check {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  width: fit-content;
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--m-text);
  cursor: pointer;
}
.as-check input {
  width: 16px;
  height: 16px;
  margin: 0;
  accent-color: var(--accent);
  cursor: pointer;
}
.as-check input:disabled {
  cursor: not-allowed;
}
.as-note {
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--accent) 22%, transparent);
  background: color-mix(in srgb, var(--accent) 7%, transparent);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--m-text-2);
}
</style>
