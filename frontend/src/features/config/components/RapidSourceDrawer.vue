<script setup lang="ts">
// features/config/components/RapidSourceDrawer.vue —— 单个分享来源的凭据抽屉
// 只写入不回显：输入框永远从空开始，只提交本次填写的字段（后端对省略字段保留原值）。
// 成功：清空输入 → toast → emit saved/close；失败：就地通用提示（不回显后端错误），保留输入便于重试。
// 保存中锁定取消/关闭/遮罩，避免请求在途时丢失结果反馈。

import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import Icon from '@/components/Icon.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import { useRapidApi } from '@/features/rapid/api'
import type { RapidProviderCapability } from '@/features/rapid/types'
import { providerLabel } from '@/features/rapid/utils'
import RapidCredentialField from './RapidCredentialField.vue'
import RapidProviderLogo from './RapidProviderLogo.vue'
import RapidSourceGuide from './RapidSourceGuide.vue'
import RapidSourceQrLogin from './RapidSourceQrLogin.vue'
import { manualGuide } from '../rapidSourceGuides'
import {
  advancedFields,
  basicFields,
  fieldLabel,
  isAnonymousReadable,
  isSecretField,
  sourceBrand,
  sourceGuide,
  sourceStatus,
} from '../rapidSourceMeta'

const props = defineProps<{ open: boolean; provider: RapidProviderCapability | null }>()
const emit = defineEmits<{ close: []; saved: [providerId: string] }>()

const api = useRapidApi()
const toast = useToast()
const { confirm } = useConfirm()

const values = reactive<Record<string, string>>({})
const busy = ref(false)
const clearing = ref(false)
const failMessage = ref('')
let disposed = false

const name = computed(() => {
  const p = props.provider
  return p ? (p.label || '').trim() || providerLabel(p.provider) : ''
})
const status = computed(() => (props.provider ? sourceStatus(props.provider) : null))
const glow = computed(() =>
  props.provider ? sourceBrand(props.provider.provider_id, name.value).from : '',
)
const basic = computed(() => (props.provider ? basicFields(props.provider.fields) : []))
const advanced = computed(() => (props.provider ? advancedFields(props.provider.fields) : []))
const hasChanges = computed(() => Object.values(values).some((v) => !!v.trim()))
const formId = computed(() => `rapid-source-form-${props.provider?.provider_id ?? 'none'}`)
const guide = computed(() => (props.provider ? manualGuide(props.provider.provider_id) : null))

function fieldId(field: string): string {
  return `rapid-${props.provider?.provider_id ?? 'none'}-${field}`
}
function placeholderFor(field: string): string {
  return props.provider?.configured ? '留空保留已保存值' : `输入${fieldLabel(field)}`
}

function setValue(field: string, value: string): void {
  values[field] = value
  failMessage.value = ''
}

function reset(): void {
  for (const key of Object.keys(values)) delete values[key]
  failMessage.value = ''
}

// 引导登录方式（目前为 App 扫码）；有则默认扫码，小白不用手填 Cookie/令牌。
const loginMethod = computed(() => props.provider?.login_methods?.[0] ?? null)
const mode = ref<'qr' | 'manual'>('manual')
function defaultMode(): 'qr' | 'manual' {
  return loginMethod.value ? 'qr' : 'manual'
}
mode.value = defaultMode()

// 切换来源或重新打开：一律从空表单、默认方式开始，不把上一次的未保存输入带过去。
watch([() => props.open, () => props.provider?.provider_id], () => {
  reset()
  mode.value = defaultMode()
})

function onLoginAuthorized(): void {
  const provider = props.provider
  if (!provider || disposed) return
  toast.success(`${name.value} · 登录成功，凭据已保存`)
  emit('saved', provider.provider_id)
  emit('close')
}

function requestClose(): void {
  if (busy.value) return
  emit('close')
}

// 保存与清除共用：提交 → 成功清空并关闭；失败只给通用提示（不回显后端错误）。
async function submit(
  provider: RapidProviderCapability,
  payload: Record<string, string>,
  done: string,
  fail: string,
): Promise<void> {
  busy.value = true
  failMessage.value = ''
  try {
    await api.sources.configure(provider.provider_id, payload)
    if (disposed) return
    reset()
    toast.success(`${name.value} · ${done}`)
    emit('saved', provider.provider_id)
    emit('close')
  } catch {
    if (!disposed) failMessage.value = fail
  } finally {
    busy.value = false
  }
}

async function save(): Promise<void> {
  const provider = props.provider
  if (!provider || busy.value || !hasChanges.value) return
  const changed: Record<string, string> = {}
  for (const field of provider.fields) {
    const value = (values[field] ?? '').trim()
    if (value) changed[field] = value
  }
  await submit(provider, changed, '凭据已保存', '保存失败，请检查填写内容后重试')
}

// 清除：对全部字段显式提交空值（后端据此删除已保存值），来源回到「未配置」。
async function clearCredentials(): Promise<void> {
  const provider = props.provider
  if (!provider || busy.value || !provider.configured) return
  const ok = await confirm({
    title: `清除${name.value}凭据？`,
    message: isAnonymousReadable(provider.provider_id)
      ? '已保存的凭据会被删除，来源回到匿名读取；使用该账号的任务可能因此失败。'
      : '已保存的凭据会被删除，需要账号的分享读取与转存将无法进行，直到重新配置；使用该账号的任务可能因此失败。',
    okText: '清除凭据',
    danger: true,
  })
  if (!ok || disposed) return
  clearing.value = true
  try {
    const empty = Object.fromEntries(provider.fields.map((field) => [field, '']))
    await submit(provider, empty, '凭据已清除', '清除失败，请稍后重试')
  } finally {
    clearing.value = false
  }
}

onBeforeUnmount(() => {
  disposed = true
  reset()
})
</script>

<template>
  <Drawer
    :open="open && !!provider"
    :title="name"
    width="460px"
    mobile="fullscreen"
    :dismissible="!busy"
    @close="requestClose"
  >
    <template v-if="provider && status">
      <section class="rapid-drawer-hero" :style="{ '--hero-glow': glow }">
        <RapidProviderLogo :provider-id="provider.provider_id" :label="name" :size="52" />
        <div class="rapid-drawer-hero-text">
          <span class="rapid-drawer-badge" :data-tone="status.tone">
            <Icon v-if="status.tone === 'saved'" name="check" :size="11" :stroke-width="3" />
            {{ status.label }}
          </span>
          <p class="rapid-drawer-guide">
            {{
              mode === 'qr' && loginMethod
                ? `用${loginMethod.label}登录，无需手动复制 Cookie 或令牌；凭据由服务端加密保存，页面不会看到。`
                : sourceGuide(provider.provider_id)
            }}
          </p>
        </div>
      </section>
      <div v-if="loginMethod" class="rapid-drawer-modes" role="group" aria-label="登录方式">
        <button
          type="button"
          data-mode="qr"
          :aria-pressed="mode === 'qr' ? 'true' : 'false'"
          :disabled="busy"
          @click="mode = 'qr'"
        >
          <Icon name="qr-code" :size="15" />
          扫码登录
        </button>
        <button
          type="button"
          data-mode="manual"
          :aria-pressed="mode === 'manual' ? 'true' : 'false'"
          :disabled="busy"
          @click="mode = 'manual'"
        >
          <Icon name="edit" :size="15" />
          手动填写
        </button>
      </div>
      <RapidSourceQrLogin
        v-if="loginMethod && mode === 'qr'"
        :key="provider.provider_id"
        class="rapid-drawer-qr"
        :provider-id="provider.provider_id"
        :name="name"
        :label="loginMethod.label"
        @authorized="onLoginAuthorized"
      />
      <form
        v-else
        :id="formId"
        class="rapid-drawer-form"
        :aria-label="`${name}来源凭据`"
        @submit.prevent="save"
      >
        <fieldset class="rapid-drawer-fieldset" :disabled="busy">
          <RapidSourceGuide
            v-if="guide"
            :guide="guide"
            :open="!provider.configured"
            :has-qr="!!loginMethod"
          />
          <div v-if="basic.length" class="rapid-drawer-basic">
            <RapidCredentialField
              v-for="field in basic"
              :key="`${provider.provider_id}:${field}`"
              :input-id="fieldId(field)"
              :name="field"
              :label="fieldLabel(field)"
              :secret="isSecretField(field)"
              :placeholder="placeholderFor(field)"
              :model-value="values[field] ?? ''"
              @update:model-value="setValue(field, $event)"
            />
          </div>
          <details v-if="advanced.length" class="rapid-drawer-advanced" :open="!basic.length">
            <summary>
              高级字段
              <span class="rapid-drawer-count">{{ advanced.length }}</span>
            </summary>
            <p class="rapid-drawer-hint">
              仅在来源账号或客户端需要时填写；临时目录请使用专用目录。
            </p>
            <div class="rapid-drawer-advanced-fields">
              <RapidCredentialField
                v-for="field in advanced"
                :key="`${provider.provider_id}:${field}`"
                :input-id="fieldId(field)"
                :name="field"
                :label="fieldLabel(field)"
                :secret="isSecretField(field)"
                :placeholder="placeholderFor(field)"
                :model-value="values[field] ?? ''"
                @update:model-value="setValue(field, $event)"
              />
            </div>
          </details>
        </fieldset>
        <p v-if="failMessage" class="rapid-drawer-error" role="alert">
          <Icon name="alert" :size="14" />
          {{ failMessage }}
        </p>
        <p class="rapid-drawer-note">
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
            <path d="M7 11V7a5 5 0 0 1 10 0v4" />
          </svg>
          <span>{{
            provider.configured
              ? '凭据加密保存，只写入不回显；留空保留已保存值，只更新本次填写的字段。'
              : '凭据加密保存，只写入不回显；只需填写该来源要求的字段。'
          }}</span>
        </p>
      </form>
    </template>
    <template #footer>
      <button
        v-if="provider?.configured"
        type="button"
        class="btn btn-ghost rapid-drawer-clear"
        data-action="clear-credentials"
        :disabled="busy"
        @click="clearCredentials"
      >
        <Icon name="trash" :size="14" />
        {{ clearing ? '清除中…' : '清除凭据' }}
      </button>
      <button
        type="button"
        class="btn btn-ghost"
        data-action="cancel"
        :disabled="busy"
        @click="requestClose"
      >
        取消
      </button>
      <button
        v-if="mode === 'manual'"
        type="submit"
        class="btn btn-primary"
        :form="formId"
        :disabled="busy || !hasChanges"
      >
        {{ busy && !clearing ? '保存中…' : '保存凭据' }}
      </button>
    </template>
  </Drawer>
</template>

<style scoped>
.rapid-drawer-hero {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 16px;
  border-radius: 16px;
  border: 1px solid var(--border);
  background:
    radial-gradient(
      320px 120px at 0% 0%,
      color-mix(in srgb, var(--hero-glow) 20%, transparent),
      transparent 72%
    ),
    var(--surface-2);
}
.rapid-drawer-hero-text {
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
}
.rapid-drawer-badge {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  height: 22px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--text-faint);
  background: color-mix(in srgb, var(--state-idle) 16%, transparent);
}
.rapid-drawer-badge[data-tone='saved'] {
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.rapid-drawer-badge[data-tone='anonymous'] {
  color: var(--state-info);
  background: color-mix(in srgb, var(--state-info) 14%, transparent);
}
.rapid-drawer-guide {
  font-size: var(--fs-sm);
  line-height: 1.65;
  color: var(--muted);
  text-wrap: pretty;
}
.rapid-drawer-form {
  margin-top: 20px;
}
/* 登录方式分段切换：扫码优先，手动填写兜底。 */
.rapid-drawer-modes {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  margin-top: 16px;
  padding: 4px;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--surface-2);
}
.rapid-drawer-modes button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 34px;
  border-radius: 9px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
  transition:
    color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.rapid-drawer-modes button:hover:not(:disabled) {
  color: var(--text);
}
.rapid-drawer-modes button[aria-pressed='true'] {
  color: var(--text-strong);
  background: var(--surface-3);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
}
.rapid-drawer-modes button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-drawer-qr {
  margin-top: 20px;
}
.rapid-drawer-fieldset {
  border: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.rapid-drawer-basic,
.rapid-drawer-advanced-fields {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.rapid-drawer-advanced {
  border-radius: 12px;
  border: 1px solid var(--border);
  background: color-mix(in srgb, var(--surface-2) 50%, transparent);
}
.rapid-drawer-advanced > summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  list-style: none;
  cursor: pointer;
  user-select: none;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
  border-radius: 12px;
}
.rapid-drawer-advanced > summary::-webkit-details-marker {
  display: none;
}
.rapid-drawer-advanced > summary::after {
  content: '';
  margin-left: auto;
  width: 7px;
  height: 7px;
  border-right: 1.5px solid currentColor;
  border-bottom: 1.5px solid currentColor;
  transform: rotate(45deg);
  opacity: 0.7;
  transition: transform var(--motion-fast) var(--easing);
}
.rapid-drawer-advanced[open] > summary::after {
  transform: rotate(-135deg);
}
.rapid-drawer-advanced > summary:hover {
  color: var(--text);
}
.rapid-drawer-advanced > summary:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-drawer-count {
  display: inline-grid;
  place-items: center;
  min-width: 20px;
  height: 18px;
  padding: 0 6px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  color: var(--text-faint);
  background: var(--surface-3);
}
.rapid-drawer-advanced[open] > summary {
  border-bottom: 1px solid var(--border);
  border-radius: 12px 12px 0 0;
}
.rapid-drawer-hint {
  padding: 12px 14px 0;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
}
.rapid-drawer-advanced-fields {
  padding: 12px 14px 14px;
}
.rapid-drawer-error {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 16px;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: var(--fs-sm);
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 9%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-error) 32%, transparent);
}
.rapid-drawer-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 18px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
}
.rapid-drawer-note svg {
  flex: 0 0 auto;
  margin-top: 3px;
}
/* 清除凭据：危险但次要的动作，靠左放，与取消/保存拉开距离防误点。 */
.drawer-footer .rapid-drawer-clear {
  margin-right: auto;
  color: var(--state-error);
}
.drawer-footer .rapid-drawer-clear:hover:not(:disabled) {
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 10%, transparent);
}
</style>
