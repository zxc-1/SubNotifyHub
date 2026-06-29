<script setup lang="ts">
// components/PromptDialog.vue —— usePrompt 的视图层（挂在 App.vue 内一个就够）
import { nextTick, ref, watch } from 'vue'
import { usePrompt } from '@/composables/usePrompt'
import Modal from './Modal.vue'
import Button from './Button.vue'

const { state, answer } = usePrompt()
const inputRef = ref<HTMLInputElement | null>(null)

// 打开时聚焦输入框，方便直接键入。
watch(
  () => state.open,
  async (open) => {
    if (!open) return
    await nextTick()
    inputRef.value?.focus()
  },
)

function submit(): void {
  answer(state.value)
}
function onEnter(): void {
  submit()
}
</script>

<template>
  <Modal :open="state.open" :title="state.title ?? '请输入'" size="sm" elevated @close="answer(null)">
    <p v-if="state.message" class="prompt-message">{{ state.message }}</p>
    <input
      ref="inputRef"
      v-model="state.value"
      class="prompt-input"
      :type="state.password ? 'password' : 'text'"
      :placeholder="state.placeholder ?? ''"
      autocomplete="off"
      @keydown.enter.prevent="onEnter"
    />
    <template #footer>
      <Button variant="secondary" @click="answer(null)">
        {{ state.cancelText ?? '取消' }}
      </Button>
      <Button :variant="state.danger ? 'danger-ghost' : 'primary'" @click="submit">
        {{ state.okText ?? '确认' }}
      </Button>
    </template>
  </Modal>
</template>

<style scoped>
.prompt-message {
  font-size: var(--fs-base);
  line-height: var(--lh-base);
  color: var(--text);
  margin-bottom: var(--space-3);
  white-space: pre-line;
}
.prompt-input {
  width: 100%;
  padding: var(--space-2) var(--space-3);
  font-size: var(--fs-base);
  color: var(--text);
  background: var(--input-bg, var(--glass-bg));
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-md);
  outline: none;
}
.prompt-input:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-glow);
}
</style>
