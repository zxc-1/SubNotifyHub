<script setup lang="ts">
import { onBeforeUnmount, reactive } from 'vue'
import { useRapidApi } from '@/features/rapid/api'
import type { RapidProviderCapability } from '@/features/rapid/types'
import { providerLabel } from '@/features/rapid/utils'

const props = defineProps<{ providers: RapidProviderCapability[] }>()
const emit = defineEmits<{ saved: [] }>()
const api = useRapidApi()
const values = reactive<Record<string, Record<string, string>>>({})
const busy = reactive<Record<string, boolean>>({})
const messages = reactive<Record<string, { text: string; error: boolean }>>({})
let disposed = false

const FIELD_LABELS: Record<string, string> = {
  cookie: '账号 Cookie',
  refresh_token: '刷新令牌',
  access_token: '访问令牌',
  user_id: '用户 ID',
  drive_id: '云盘 ID',
  temp_dir_id: '临时目录 ID',
  temp_dir_path: '临时目录路径',
  auth_protocol: '登录方式',
  client_id: '客户端 ID',
  client_secret: '客户端密钥',
  device_id: '设备 ID',
  captcha_token: '验证令牌',
  captcha_sign: '验证签名',
  captcha_timestamp: '验证时间戳',
  client_version: '客户端版本',
  package_name: '客户端包名',
  user_agent: '客户端标识',
  session_key: '会话密钥',
  session_secret: '会话密钥签名',
}
const BASIC_FIELDS = new Set([
  'cookie',
  'access_token',
  'refresh_token',
  'session_key',
  'session_secret',
])
function fields(item: RapidProviderCapability, advanced = false): string[] {
  return item.fields.filter((field) => BASIC_FIELDS.has(field) !== advanced)
}
function isSecret(field: string): boolean {
  return /cookie|token|secret|sign|session_key/i.test(field)
}
function valueFor(providerId: string, field: string): string {
  return values[providerId]?.[field] ?? ''
}
function setValue(providerId: string, field: string, event: Event): void {
  values[providerId] ??= {}
  values[providerId][field] = (event.target as HTMLInputElement).value
  delete messages[providerId]
}
function hasChanges(providerId: string): boolean {
  return Object.values(values[providerId] ?? {}).some((value) => !!value.trim())
}
async function save(item: RapidProviderCapability): Promise<void> {
  const id = item.provider_id
  if (busy[id] || disposed || !hasChanges(id)) return
  const changed = Object.fromEntries(
    item.fields
      .map((field) => [field, valueFor(id, field).trim()] as const)
      .filter(([, value]) => !!value),
  )
  busy[id] = true
  delete messages[id]
  try {
    await api.sources.configure(id, changed)
    if (disposed) return
    values[id] = {}
    messages[id] = { text: '来源配置已保存 · 浏览分享时验证', error: false }
    emit('saved')
  } catch {
    if (!disposed) messages[id] = { text: '保存失败，请检查填写内容后重试', error: true }
  } finally {
    busy[id] = false
  }
}
onBeforeUnmount(() => {
  disposed = true
  for (const id of Object.keys(values)) delete values[id]
})
</script>

<template>
  <div class="rapid-source-forms">
    <p class="rapid-source-note">凭据只写入，不回显。留空保留已保存值；每个来源单独保存。</p>
    <details v-for="item in props.providers" :key="item.provider_id" class="rapid-source-form">
      <summary>
        {{ providerLabel(item.provider) }}
        <span>{{
          item.configured
            ? '已配置 · 待验证'
            : item.provider_id === 'pan123'
              ? '可匿名读取'
              : '待配置'
        }}</span>
      </summary>
      <form :aria-label="`${providerLabel(item.provider)}来源凭据`" @submit.prevent="save(item)">
        <div class="rapid-source-fields">
          <label
            v-for="field in fields(item)"
            :key="field"
            :for="`rapid-${item.provider_id}-${field}`"
          >
            <span>{{ FIELD_LABELS[field] || field }}</span>
            <input
              :id="`rapid-${item.provider_id}-${field}`"
              :name="field"
              class="form-input"
              :type="isSecret(field) ? 'password' : 'text'"
              :value="valueFor(item.provider_id, field)"
              autocomplete="off"
              :disabled="busy[item.provider_id]"
              placeholder="留空保留已保存值"
              @input="setValue(item.provider_id, field, $event)"
            />
          </label>
        </div>
        <details v-if="fields(item, true).length" class="rapid-source-advanced">
          <summary>高级字段</summary>
          <p class="rapid-source-note">仅在来源账号或客户端需要时填写。临时目录应使用专用目录。</p>
          <div class="rapid-source-fields">
            <label
              v-for="field in fields(item, true)"
              :key="field"
              :for="`rapid-${item.provider_id}-${field}`"
            >
              <span>{{ FIELD_LABELS[field] || field }}</span>
              <input
                :id="`rapid-${item.provider_id}-${field}`"
                :name="field"
                class="form-input"
                :type="isSecret(field) ? 'password' : 'text'"
                :value="valueFor(item.provider_id, field)"
                autocomplete="off"
                :disabled="busy[item.provider_id]"
                placeholder="留空保留已保存值"
                @input="setValue(item.provider_id, field, $event)"
              />
            </label>
          </div>
        </details>
        <div class="rapid-source-actions">
          <button
            type="submit"
            class="btn btn-secondary btn-sm"
            :disabled="busy[item.provider_id] || !hasChanges(item.provider_id)"
          >
            {{ busy[item.provider_id] ? '保存中…' : '保存此来源' }}
          </button>
          <p
            v-if="messages[item.provider_id]"
            role="status"
            :class="{ 'is-error': messages[item.provider_id].error }"
          >
            {{ messages[item.provider_id].text }}
          </p>
        </div>
      </form>
    </details>
  </div>
</template>

<style scoped>
.rapid-source-forms {
  margin-top: 16px;
}
.rapid-source-note {
  font-size: var(--fs-sm, 0.85rem);
  color: var(--muted);
  line-height: 1.6;
}
.rapid-source-form {
  border: 1px solid var(--border);
  border-radius: 10px;
  margin-top: 8px;
  padding: 12px;
}
.rapid-source-form > summary {
  cursor: pointer;
  color: var(--text);
  font-weight: 500;
}
.rapid-source-form > summary span {
  color: var(--muted);
  font-size: var(--fs-sm, 0.85rem);
  margin-left: 8px;
  font-weight: 400;
}
.rapid-source-fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 230px), 1fr));
  gap: 12px;
  margin-top: 12px;
}
.rapid-source-fields label {
  min-width: 0;
  display: grid;
  gap: 6px;
  font-size: var(--fs-sm, 0.85rem);
  color: var(--text);
}
.rapid-source-fields input {
  width: 100%;
  min-width: 0;
}
.rapid-source-advanced {
  margin-top: 14px;
  color: var(--muted);
  font-size: var(--fs-sm, 0.85rem);
}
.rapid-source-advanced summary {
  cursor: pointer;
}
.rapid-source-actions {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  align-items: center;
  margin-top: 14px;
}
.rapid-source-actions p {
  margin: 0;
  font-size: var(--fs-sm, 0.85rem);
  color: var(--muted);
}
.rapid-source-actions .is-error {
  color: var(--state-error);
}
summary:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
}
</style>
