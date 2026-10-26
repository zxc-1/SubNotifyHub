<script setup lang="ts">
// features/config/components/FieldSecret.vue —— 密钥字段：显隐切换 + 复制 + 清除
// 旧版蓝本：static/admin_config/src/components/fieldSecret.js + styles/forms.css .field-secret
// 已保存的密钥（original 非空，通常是后端脱敏串）：输入框保持为空，占位文字写「已设置」。
//   - 输入新值 = 更换；把输入删光 = 回到「保持不变」，store 写回原值，不会删除。
//   - 只有点「清除」才把值置空（保存时删除），保存前可以撤销。
// standalone 模式不接 store（例如 HDHive 账号弹窗里的密码框），行为同普通输入框。

import { computed, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { useToast } from '@/composables/useToast'
import { copyText } from '../copy'
import { useConfigStore } from '../store'
import { useTileLayout } from '../layout'
import CfgField from './CfgField.vue'

interface Props {
  id: string
  label: string
  hint?: string
  placeholder?: string
  allowCopy?: boolean
  standalone?: boolean
  modelValue?: string
  wide?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  allowCopy: true,
  standalone: false,
})
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const store = useConfigStore()
const toast = useToast()
const tile = useTileLayout()

const reveal = ref(false)

function text(v: unknown): string {
  return v == null ? '' : String(v)
}

const savedRaw = computed(() => (props.standalone ? '' : text(store.original[props.id])))
const currentRaw = computed(() =>
  props.standalone ? (props.modelValue ?? '') : text(store.current[props.id]),
)
const hasSaved = computed(() => savedRaw.value.trim().length > 0)
const pendingClear = computed(() => hasSaved.value && currentRaw.value === '')
const edited = computed(
  () => hasSaved.value && currentRaw.value !== '' && currentRaw.value !== savedRaw.value,
)

const value = computed({
  get: () => {
    if (props.standalone || !hasSaved.value) return currentRaw.value
    return edited.value ? currentRaw.value : ''
  },
  set: (v: string) => {
    if (props.standalone) {
      emit('update:modelValue', v)
      return
    }
    if (hasSaved.value && v === '') {
      store.setField(props.id, savedRaw.value)
      return
    }
    store.setField(props.id, v)
  },
})

const placeholderText = computed(() => {
  if (pendingClear.value) return '将在保存时清除'
  if (hasSaved.value && !edited.value) return '已设置，留空则保持不变'
  return props.placeholder
})

// 设置卡片右上角的徽标：一眼看出这个密钥是已保存、要更换还是要清除。
const badge = computed<{ text: string; tone: 'ok' | 'warn' | 'accent' | 'idle' } | null>(() => {
  if (props.standalone || !tile) return null
  if (pendingClear.value) return { text: '保存时清除', tone: 'warn' }
  if (edited.value) return { text: '将更换', tone: 'accent' }
  if (hasSaved.value) return { text: '已保存', tone: 'ok' }
  return { text: '未设置', tone: 'idle' }
})

// 只有本次新输入的明文才可显示、复制；已保存的值前端拿到的只是脱敏串。
const hasPlainValue = computed(() => value.value !== '')

function clearSaved(): void {
  store.setField(props.id, '')
}

function undoClear(): void {
  store.setField(props.id, savedRaw.value)
}

async function onCopy(): Promise<void> {
  if (await copyText(value.value || '')) toast.info('已复制到剪贴板')
  else toast.error('复制失败：浏览器拒绝访问剪贴板')
}
</script>

<template>
  <CfgField
    :label="label"
    :label-for="id"
    :desc="hint"
    :desc-id="`${id}__hint`"
    :wide="wide"
    :badge="badge?.text ?? ''"
    :badge-tone="badge?.tone ?? 'idle'"
  >
    <div class="field-secret">
      <input
        :id="id"
        v-model="value"
        :type="reveal ? 'text' : 'password'"
        class="form-input"
        :class="{ 'is-pending-clear': pendingClear }"
        :placeholder="placeholderText"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
        :aria-describedby="hint ? `${id}__hint` : undefined"
      />
      <div class="field-secret-actions">
        <button
          type="button"
          data-action="toggle-secret"
          :data-target="id"
          :title="reveal ? '隐藏' : '显示'"
          :aria-label="reveal ? '隐藏' : '显示'"
          :disabled="!hasPlainValue"
          @click="reveal = !reveal"
        >
          <Icon :name="reveal ? 'eye-off' : 'eye'" :size="14" />
        </button>
        <button
          v-if="allowCopy"
          type="button"
          data-action="copy-secret"
          :data-target="id"
          title="复制"
          aria-label="复制"
          :disabled="!hasPlainValue"
          @click="onCopy"
        >
          <Icon name="copy" :size="14" />
        </button>
      </div>
    </div>
    <template v-if="!standalone && hasSaved && (!tile || !edited)" #below>
      <!-- 状态写在输入框占位文字里，这一行只放动作，避免同一句话出现两次。 -->
      <span class="field-secret-state" :class="{ pending: pendingClear }">
        <button
          v-if="pendingClear"
          type="button"
          data-action="undo-clear-secret"
          @click="undoClear"
        >
          撤销清除
        </button>
        <template v-else-if="edited">保存后替换已保存的值</template>
        <button
          v-else
          type="button"
          data-action="clear-secret"
          :aria-label="`清除${label}`"
          @click="clearSaved"
        >
          {{ tile ? '清除' : '清除已保存的值' }}
        </button>
      </span>
    </template>
  </CfgField>
</template>

<style scoped>
/* 密钥字段（显隐/复制按钮）私有样式（从 config.css 迁入，去 .legacy-page-config 前缀）。
   .form-input 基样仍由 shared-base/config.css 全局提供，此处仅 .field-secret 内的定位覆盖。
   button:focus-visible 仍在 config.css 全局共享 a11y 逗号组。 */
.field-secret-state {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  font-size: var(--fs-xs);
  color: var(--faint);
  white-space: nowrap;
}
.field-secret-state.pending {
  color: var(--state-warning);
}
.field-secret-state button {
  font-size: var(--fs-xs);
  color: var(--muted);
  cursor: pointer;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, currentColor 40%, transparent);
  text-underline-offset: 3px;
}
.field-secret-state button:hover {
  color: var(--text-strong);
}
.field-secret-state.pending button {
  color: var(--state-warning);
}
.field-secret {
  position: relative;
}
.field-secret .form-input {
  padding-right: 76px;
}
.field-secret .form-input.is-pending-clear::placeholder {
  color: var(--state-warning);
}
.field-secret-actions {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  display: flex;
  gap: 2px;
}
.field-secret-actions button {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  color: var(--muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  position: relative;
  transition: all var(--motion-fast) var(--easing);
} /* 命中区扩展到 44×44 */
.field-secret-actions button::before {
  content: '';
  position: absolute;
  inset: -8px;
  border-radius: inherit;
}
.field-secret-actions button:hover:not(:disabled) {
  background: var(--surface-1);
  color: var(--text);
}
.field-secret-actions button:disabled {
  opacity: 0.35;
  cursor: default;
}
.field-secret-actions svg {
  width: 14px;
  height: 14px;
}
</style>
