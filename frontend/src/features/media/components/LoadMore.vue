<script setup lang="ts">
// features/media/components/LoadMore.vue —— 游标列表底部：加载更多，滚到底自动加载
// total 常为 null（后端不承诺总数），这时只说「已加载 N 条」。
import { onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps<{
  hasMore: boolean
  loading: boolean
  loaded: number
  total?: number | null
}>()
const emit = defineEmits<{ more: [] }>()

const sentinel = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

watch(
  sentinel,
  (el) => {
    observer?.disconnect()
    observer = null
    if (!el || typeof IntersectionObserver === 'undefined') return
    observer = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting) && props.hasMore && !props.loading) emit('more')
    })
    observer.observe(el)
  },
  { flush: 'post' },
)
onBeforeUnmount(() => observer?.disconnect())
</script>

<template>
  <div class="m-load-more">
    <span class="m-load-more-count">{{
      total == null ? `已加载 ${loaded} 条` : `共 ${total} 条`
    }}</span>
    <button
      v-if="hasMore"
      ref="sentinel"
      type="button"
      class="m-btn m-btn-sm m-btn-glass"
      data-test="load-more"
      :disabled="loading"
      @click="emit('more')"
    >
      {{ loading ? '加载中…' : '加载更多' }}
    </button>
  </div>
</template>

<style scoped>
.m-load-more {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 12px 0 4px;
  color: var(--m-text-3);
  font-size: 12px;
}
</style>
