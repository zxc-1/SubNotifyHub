<script lang="ts">
export interface ToggleItem {
  id: string
  label: string
  enabled: boolean
  /** 写在这一项后面的说明，例如「全局停用，开了也不会用」 */
  hint?: string | null
}
</script>

<script setup lang="ts">
// features/media/components/OrderedToggleList.vue —— 可排序、可逐项启停的列表（搜索来源、质量顺序）
// v-model 是整张表；上移、下移交换相邻两项，开关只改那一项的 enabled。
const props = withDefaults(
  defineProps<{
    modelValue: ToggleItem[]
    label?: string
    disabled?: boolean
    toggles?: boolean
  }>(),
  { label: undefined, disabled: false, toggles: true },
)
const emit = defineEmits<{ 'update:modelValue': [items: ToggleItem[]] }>()

function move(index: number, delta: -1 | 1): void {
  const target = index + delta
  if (target < 0 || target >= props.modelValue.length) return
  const next = [...props.modelValue]
  ;[next[index], next[target]] = [next[target], next[index]]
  emit('update:modelValue', next)
}

function toggle(index: number, event: Event): void {
  const enabled = (event.target as HTMLInputElement).checked
  emit(
    'update:modelValue',
    props.modelValue.map((item, i) => (i === index ? { ...item, enabled } : item)),
  )
}
</script>

<template>
  <ol class="otl" :aria-label="label">
    <li
      v-for="(item, index) in modelValue"
      :key="item.id"
      class="otl-item"
      :class="{ 'is-off': toggles && !item.enabled }"
      :data-item="item.id"
    >
      <span class="otl-pos m-num">{{ index + 1 }}</span>
      <input
        v-if="toggles"
        type="checkbox"
        role="switch"
        class="m-switch"
        :checked="item.enabled"
        :aria-label="`启用 ${item.label}`"
        :disabled="disabled"
        @change="toggle(index, $event)"
      />
      <span class="otl-label">
        {{ item.label }}
        <small v-if="item.hint" class="otl-hint">{{ item.hint }}</small>
      </span>
      <span class="otl-moves">
        <button
          type="button"
          class="otl-move"
          data-move="up"
          :aria-label="`上移 ${item.label}`"
          :disabled="disabled || index === 0"
          @click="move(index, -1)"
        >
          ↑
        </button>
        <button
          type="button"
          class="otl-move"
          data-move="down"
          :aria-label="`下移 ${item.label}`"
          :disabled="disabled || index === modelValue.length - 1"
          @click="move(index, 1)"
        >
          ↓
        </button>
      </span>
    </li>
  </ol>
</template>

<style scoped>
.otl {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.otl-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  border-radius: var(--radius-sm, 8px);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
.otl-item.is-off .otl-label {
  color: var(--m-text-3);
}
.otl-pos {
  width: 18px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
  text-align: right;
}
.otl-label {
  flex: 1;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px 8px;
  font-size: var(--fs-sm);
}
.otl-hint {
  font-size: var(--fs-xs);
  color: var(--state-warning);
}
.otl-moves {
  display: inline-flex;
  gap: 2px;
}
.otl-move {
  width: 26px;
  height: 26px;
  border-radius: 6px;
  border: 1px solid var(--m-line);
  background: none;
  color: var(--m-text-2);
  cursor: pointer;
}
.otl-move:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.otl-move:not(:disabled):hover {
  color: var(--m-text);
  background: var(--m-fill-2);
}
</style>
