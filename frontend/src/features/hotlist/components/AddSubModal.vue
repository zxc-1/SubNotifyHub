<script setup lang="ts">
// features/hotlist/components/AddSubModal.vue —— 用豆瓣链接订阅内置榜单以外的片单
// 只发后端 /add 读的字段（chat_id / url / filters / include_current）；旧版的「订阅策略」「推送方式」后端不读，已去掉。
// 新订阅和 Telegram 一样只追之后新上榜的；勾「同时处理当前榜单前 N 名」时后端先做基线，再按订阅规则补抓前 N 名。
// 同一会话已订阅的榜单在这里先拦下，指向编辑规则（后端也不会覆盖，返回 already_subscribed）。
import { computed, ref, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import RuleTags from './RuleTags.vue'
import type { AddSubscriptionInput, AutoRules, Subscription } from '../api'
import { newSubscriptionFilters, ruleTags } from '../hotlistView'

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

// 「同时处理当前榜单前 N 名」：与后端 clamp_include_current 同一范围
const INCLUDE_MIN = 1
const INCLUDE_MAX = 50
const INCLUDE_DEFAULT = '10'
const includeCurrent = ref(false)
// type="number" 的 v-model 会把能转成数的输入转成 number，空串保持字符串
const includeCount = ref<string | number>(INCLUDE_DEFAULT)
const includeError = ref('')
const includeN = computed(() => parseIncludeCount(includeCount.value))
// 复制的规则里「只取前 N 名」比要处理的少时，超出的名次不会建订阅
const ruleTopN = computed(() => (copyDefaults.value ? Number(props.defaultRules.auto_top_n) || 0 : 0))

watch(
  () => props.open,
  (open) => {
    if (!open) return
    chatId.value = props.prefChatId ? String(props.prefChatId) : ''
    url.value = ''
    urlError.value = ''
    chatIdError.value = ''
    useDefaults.value = true
    includeCurrent.value = false
    includeCount.value = INCLUDE_DEFAULT
    includeError.value = ''
  },
  { immediate: true },
)

/** 只认 1–50 的整数；其余返回 null，由提交时提示，不悄悄改成别的数 */
function parseIncludeCount(raw: string | number): number | null {
  const v = String(raw ?? '').trim()
  if (!/^\d+$/.test(v)) return null
  const n = Number(v)
  return n >= INCLUDE_MIN && n <= INCLUDE_MAX ? n : null
}
function onIncludeInput(): void {
  if (includeError.value && includeN.value !== null) includeError.value = ''
}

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
  includeError.value = ''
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
  if (includeCurrent.value && includeN.value === null) {
    includeError.value = `名次要是 ${INCLUDE_MIN}–${INCLUDE_MAX} 的整数`
    focusInvalid('addSubIncludeCount')
    return
  }
  const input: AddSubscriptionInput = { chat_id: cid.id, url: trimmed }
  const filters = copyDefaults.value ? newSubscriptionFilters(props.defaultRules) : undefined
  if (filters) input.filters = filters
  if (includeCurrent.value && includeN.value !== null) input.include_current = includeN.value
  emit('submit', input)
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

      <div class="as-current" :class="{ 'is-off': !includeCurrent }">
        <div class="as-current-row">
          <label class="as-check">
            <input id="addSubIncludeCurrent" v-model="includeCurrent" type="checkbox" />
            <span>同时处理当前榜单前</span>
          </label>
          <input
            id="addSubIncludeCount"
            v-model="includeCount"
            type="number"
            class="m-input as-count"
            inputmode="numeric"
            :min="INCLUDE_MIN"
            :max="INCLUDE_MAX"
            step="1"
            :disabled="!includeCurrent"
            aria-label="同时处理当前榜单的前几名（1–50）"
            :aria-invalid="includeError ? 'true' : undefined"
            aria-describedby="addSubIncludeError"
            @input="onIncludeInput"
          />
          <span class="as-current-unit">名</span>
        </div>
        <p id="addSubIncludeError" class="as-error" role="alert" :hidden="!includeError">{{ includeError }}</p>
      </div>

      <p v-if="!includeCurrent" class="as-note">
        添加后只追之后新上榜的：榜单上现有的条目不会自动建订阅。要一起处理，勾上面一项，或者之后在订阅卡片上点「补抓」。
      </p>
      <p v-else class="as-note">
        添加后马上处理当前榜单{{ includeN ? `前 ${includeN} 名` : '前几名' }}：{{ copyDefaults ? '按规则给符合的建订阅' : '每条都建订阅（不复制规则就不做筛选）' }}，并往该会话发一条 Telegram 汇总；要等处理完才返回，可能要一两分钟。<template v-if="ruleTopN && includeN && ruleTopN < includeN">规则只取前 {{ ruleTopN }} 名，排在后面的不会建订阅。</template>
      </p>
    </div>

    <template #footer>
      <button type="button" class="m-btn m-btn-ghost" @click="emit('close')">取消</button>
      <button type="button" class="m-btn m-btn-primary" :disabled="submitting" :aria-busy="submitting ? 'true' : undefined" @click="onSubmit">
        {{ submitting ? (includeCurrent ? '添加并处理中…' : '添加中…') : '添加' }}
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
.as-current {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.as-current-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.as-current .m-input.as-count {
  width: 72px;
  text-align: center;
}
.as-current-unit {
  font-size: var(--fs-base);
  color: var(--m-text);
}
.as-current.is-off .as-current-unit {
  color: var(--m-text-3);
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
