<script setup lang="ts">
// features/config/components/FieldTags.vue —— 列表字段的标签输入（IP / ID）
// 回车、逗号、空格、失焦或粘贴时拆分；无效项标红；退格删除最后一项。
// 提交的仍是数组；int 类有效项存成数字，和后端返回的类型一致，避免「加了又删」被判为已修改。

import { computed, ref } from 'vue'
import { useConfigStore } from '../store'
import { isIntToken, isIpOrCidr, parseIntToken } from '../validators'
import CfgField from './CfgField.vue'

interface Props {
  id: string
  label: string
  kind?: 'ip' | 'int' | 'text'
  hint?: string
  placeholder?: string
  // 有无效项时显示的后果说明（各字段后端处理方式不同）
  invalidHint?: string
  // 后端什么时候整次拒绝保存（services/admin_config/env_codec.py validate_field_value）：
  // any = 有一项无效就拒绝；all = 全部无效才拒绝。不传表示无效项只是被丢弃，不拦保存。
  rejects?: 'any' | 'all'
  emptyText?: string
  // 标签行右侧的徽标：有几项；为空时显示 emptyReadout（例如「不限」），不传就不显示
  unit?: string
  emptyReadout?: string
  wide?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  kind: 'text',
  placeholder: '输入后回车',
  invalidHint: '',
  emptyText: '',
  unit: '项',
  emptyReadout: '',
})

const store = useConfigStore()
const draft = ref('')
const inputRef = ref<HTMLInputElement | null>(null)

const items = computed<Array<string | number>>(() => {
  const v = store.current[props.id]
  if (Array.isArray(v)) return v as Array<string | number>
  if (typeof v === 'string' && v.trim()) return v.split(/[,\s]+/).filter(Boolean)
  return []
})

function isValid(token: string): boolean {
  if (props.kind === 'ip') return isIpOrCidr(token)
  if (props.kind === 'int') return isIntToken(token)
  return token.length > 0
}

const invalidCount = computed(() => items.value.filter((t) => !isValid(String(t))).length)

if (props.rejects) {
  const rejects = props.rejects
  store.registerFieldCheck({
    ids: [props.id],
    label: props.label,
    error: () => {
      if (!invalidCount.value) return ''
      if (rejects === 'any') return `${invalidCount.value} 项格式不正确`
      return invalidCount.value === items.value.length ? '没有一项格式正确' : ''
    },
  })
}

// 说明：列表为空时换成 emptyText；出错时只显示错误。
const descText = computed(() => {
  if (invalidCount.value) return ''
  return !items.value.length && props.emptyText ? props.emptyText : (props.hint ?? '')
})
const badge = computed(() => {
  if (!items.value.length) return props.emptyReadout
  return `${items.value.length} ${props.unit}`
})
const describedBy = computed(() => {
  const ids = [
    invalidCount.value ? `${props.id}__error` : '',
    descText.value ? `${props.id}__hint` : '',
  ]
  return ids.filter(Boolean).join(' ') || undefined
})

// int 类按后端 int() 的规则换成数字：+123、1_000、全角数字都存成 123 / 1000
function normalize(token: string): string | number {
  if (props.kind !== 'int') return token
  return parseIntToken(token) ?? token
}

function commit(raw: string): void {
  const tokens = raw
    .split(/[,，;；\s]+/)
    .map((t) => t.trim())
    .filter(Boolean)
  if (!tokens.length) return
  const next = items.value.slice()
  // 按换算后的值去重：+123 和 123 是同一个 ID
  const seen = new Set(next.map((t) => String(t)))
  for (const t of tokens) {
    const value = normalize(t)
    if (seen.has(String(value))) continue
    seen.add(String(value))
    next.push(value)
  }
  store.setField(props.id, next)
}

function removeAt(index: number): void {
  const next = items.value.slice()
  next.splice(index, 1)
  store.setField(props.id, next)
  inputRef.value?.focus()
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'Enter' || e.key === ',' || e.key === '，' || e.key === ' ') {
    if (!draft.value.trim()) return
    e.preventDefault()
    commit(draft.value)
    draft.value = ''
    return
  }
  if (e.key === 'Backspace' && !draft.value && items.value.length) {
    removeAt(items.value.length - 1)
  }
}

function onBlur(): void {
  if (!draft.value.trim()) return
  commit(draft.value)
  draft.value = ''
}

function onPaste(e: ClipboardEvent): void {
  const text = e.clipboardData?.getData('text') ?? ''
  if (!/[,，;；\s]/.test(text)) return
  e.preventDefault()
  commit(draft.value + text)
  draft.value = ''
}
</script>

<template>
  <CfgField
    :label="label"
    :label-for="`${id}__input`"
    :desc="descText"
    :desc-id="`${id}__hint`"
    :badge="badge"
    :badge-tone="items.length ? 'strong' : 'idle'"
    :class="{ 'cfg-span': wide }"
  >
    <div class="cfg-tags" :class="{ 'has-invalid': invalidCount > 0 }" :data-field="id">
      <span
        v-for="(t, i) in items"
        :key="`${t}-${i}`"
        class="cfg-tag"
        :class="{ invalid: !isValid(String(t)) }"
        :title="isValid(String(t)) ? undefined : '格式不正确'"
      >
        <span class="cfg-tag-text">{{ t }}</span>
        <button type="button" class="cfg-tag-remove" :aria-label="`删除 ${t}`" @click="removeAt(i)">
          ×
        </button>
      </span>
      <input
        :id="`${id}__input`"
        ref="inputRef"
        v-model="draft"
        class="cfg-tags-input"
        type="text"
        :placeholder="items.length ? '' : placeholder"
        autocomplete="off"
        spellcheck="false"
        :aria-describedby="describedBy"
        @keydown="onKeydown"
        @blur="onBlur"
        @paste="onPaste"
      />
    </div>
    <template v-if="invalidCount" #below>
      <span :id="`${id}__error`" class="form-error" role="alert">
        {{ invalidCount }} 项格式不正确{{ invalidHint ? `：${invalidHint}` : '' }}
      </span>
    </template>
  </CfgField>
</template>

<style scoped>
.cfg-tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-height: 38px;
  padding: 5px 8px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-2);
  cursor: text;
  transition:
    border-color var(--motion-fast) var(--easing),
    box-shadow var(--motion-fast) var(--easing);
}
.cfg-tags:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 15%, transparent);
}
.cfg-tags.has-invalid {
  border-color: color-mix(in srgb, var(--state-error) 55%, var(--border));
}
.cfg-tag {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  height: 26px;
  padding: 0 4px 0 9px;
  border-radius: 7px;
  background: var(--surface-3);
  border: 1px solid var(--border);
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
  color: var(--text);
}
.cfg-tag.invalid {
  color: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 45%, transparent);
  background: var(--state-error-soft, rgba(239, 68, 68, 0.1));
}
.cfg-tag-remove {
  width: 20px;
  height: 20px;
  border-radius: 5px;
  color: var(--faint);
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
}
.cfg-tag-remove:hover {
  color: var(--text);
  background: var(--surface-2);
}
.cfg-tags-input {
  flex: 1 1 120px;
  min-width: 80px;
  height: 26px;
  border: 0;
  background: transparent;
  color: var(--text);
  font-size: var(--fs-base);
}
.cfg-tags-input:focus {
  outline: none;
}
.cfg-tags-input::placeholder {
  color: var(--faint);
}
</style>
