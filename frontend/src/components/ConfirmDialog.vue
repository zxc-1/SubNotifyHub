<script setup lang="ts">
// components/ConfirmDialog.vue —— useConfirm 的视图层（挂在 App.vue 内一个就够）
import { useConfirm } from '@/composables/useConfirm'
import Modal from './Modal.vue'
import Button from './Button.vue'

const { state, answer } = useConfirm()
</script>

<template>
  <Modal
    :open="state.open"
    :title="state.title ?? '请确认'"
    size="sm"
    @close="answer(false)"
  >
    <p class="confirm-message">{{ state.message }}</p>
    <template #footer>
      <Button variant="secondary" @click="answer(false)">
        {{ state.cancelText ?? '取消' }}
      </Button>
      <Button :variant="state.danger ? 'danger-ghost' : 'primary'" @click="answer(true)">
        {{ state.okText ?? '确认' }}
      </Button>
    </template>
  </Modal>
</template>

<style scoped>
.confirm-message {
  font-size: var(--fs-base);
  line-height: var(--lh-base);
  color: var(--text);
}
</style>
