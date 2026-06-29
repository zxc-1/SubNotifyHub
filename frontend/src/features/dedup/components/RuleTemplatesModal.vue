<script setup lang="ts">
// features/dedup/components/RuleTemplatesModal.vue —— 规则模板弹窗
// 把规则模板网格（TemplatesGrid）包进通用 Modal，从重复清理工具栏的「规则」按钮唤起。
// 原 dedup 设置 tab 已删，规则模板是唯一保留项，迁此弹窗就近管理（靠近扫描 CTA）。
import { watch } from 'vue'
import Modal from '@/components/Modal.vue'
import TemplatesGrid from './TemplatesGrid.vue'
import { useDedupStore } from '../store'

interface Props {
  open: boolean
}
const props = defineProps<Props>()
const emit = defineEmits<{ (e: 'close'): void }>()

const store = useDedupStore()

watch(
  () => props.open,
  (v) => {
    if (v) void store.loadTemplates()
  },
)
</script>

<template>
  <Modal
    :open="open"
    id="ruleTemplatesModal"
    title="规则模板"
    feature="dedup"
    size="lg"
    @close="emit('close')"
  >
    <TemplatesGrid />

    <template #footer>
      <button class="btn btn-ghost" type="button" @click="store.loadTemplates()">刷新</button>
      <button class="btn btn-primary" type="button" @click="emit('close')">完成</button>
    </template>
  </Modal>
</template>
