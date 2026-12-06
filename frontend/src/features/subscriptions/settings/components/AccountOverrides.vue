<script setup lang="ts">
// features/subscriptions/settings/components/AccountOverrides.vue —— 按账号覆盖一个开关
// 用在「删除订阅时删不删文件」（cleanup.accounts）和「换成更好的版本后删不删旧的」（cleanup.upgrade_accounts）：
// 字典里有这个账号就按它的 true / false，没有就跟随全局。后端整个替换这个字典，所以每次改都发出完整的字典。
// 字典里有、账号列表里没有的（账号删了）也列出来，可以选回跟随全局去掉它。
import { computed } from 'vue'
import { bindingLabel } from '@/api/media/directories'
import type { CloudAccountView } from '@/types/media'

type Choice = 'inherit' | 'on' | 'off'

const props = withDefaults(
  defineProps<{
    accounts: CloudAccountView[]
    modelValue: Record<string, boolean>
    /** 开、关两个选项的说法，例如「删除 / 保留」 */
    on: string
    off: string
    /** 全局现在是什么，写进「跟随全局」的提示里 */
    fallback: string
    disabled?: boolean
  }>(),
  { disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [value: Record<string, boolean>] }>()

const rows = computed(() => {
  const known = props.accounts.map((a) => ({
    id: a.binding_id,
    label: bindingLabel(a.binding_id, props.accounts),
    gone: false,
  }))
  const missing = Object.keys(props.modelValue)
    .filter((id) => !props.accounts.some((a) => a.binding_id === id))
    .map((id) => ({ id, label: id, gone: true }))
  return [...known, ...missing]
})

function choiceOf(id: string): Choice {
  if (!(id in props.modelValue)) return 'inherit'
  return props.modelValue[id] ? 'on' : 'off'
}

function choose(id: string, choice: Choice): void {
  const next = { ...props.modelValue }
  if (choice === 'inherit') delete next[id]
  else next[id] = choice === 'on'
  emit('update:modelValue', next)
}

const choices = computed<Array<{ value: Choice; label: string; title?: string }>>(() => [
  { value: 'inherit', label: '跟随全局', title: `跟随全局：${props.fallback}` },
  { value: 'on', label: props.on },
  { value: 'off', label: props.off },
])
</script>

<template>
  <div class="ao">
    <p v-if="rows.length === 0" class="ao-empty" data-test="no-accounts">
      还没有网盘账号：先在「配置」里加账号。
    </p>
    <ul v-else class="ao-list">
      <li v-for="row in rows" :key="row.id" class="ao-row" :data-account="row.id">
        <span class="ao-name">
          {{ row.label }}
          <span v-if="row.gone" class="ao-gone">账号已不在</span>
        </span>
        <span class="m-seg is-sm ao-seg" role="group" :aria-label="row.label">
          <button
            v-for="c in choices"
            :key="c.value"
            type="button"
            :class="{ 'is-active': choiceOf(row.id) === c.value }"
            :aria-pressed="choiceOf(row.id) === c.value"
            :data-choice="c.value"
            :title="c.title"
            :disabled="disabled"
            @click="choose(row.id, c.value)"
          >
            {{ c.label }}
          </button>
        </span>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.ao-empty {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ao-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.ao-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 12px;
  padding: 6px 10px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
.ao-name {
  min-width: 0;
  font-size: var(--fs-sm);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.ao-gone {
  margin-left: 6px;
  font-size: var(--fs-xs);
  color: var(--state-warning);
}
.ao-seg {
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}
.ao-seg::-webkit-scrollbar {
  display: none;
}
.ao-seg > button {
  flex-shrink: 0;
  white-space: nowrap;
}
</style>
