<script setup lang="ts">
// components/AsyncState.vue —— 统一异步三态包裹器（loading / error / empty / ready）
// 把散落各页的「加载中 / 出错重试 / 空态 / 正常内容」收敛为一处声明式渲染。
//
// 优先级：loading > error > empty > 默认插槽（ready）。
// 用法：
//   <AsyncState :loading="store.loading" :error="store.error" :empty="!rows.length"
//               empty-title="暂无数据" :retry="store.reload">
//     <DataList :rows="rows" />
//     <template #empty> …自定义空态… </template>   <!-- 可选，覆盖默认 EmptyState -->
//   </AsyncState>
//
// 设计：error/empty 各提供具名插槽以便定制；未提供时回退到共享组件。
// 复用 LoadingCard / ErrorCard / EmptyState，三者均为 token 化 scoped 组件，
// 不依赖任何 .legacy-page-* 命名空间，可安全用于任意页面。
import LoadingCard from './LoadingCard.vue'
import ErrorCard from './ErrorCard.vue'
import EmptyState from './EmptyState.vue'

withDefaults(
  defineProps<{
    loading?: boolean
    error?: string | null
    empty?: boolean
    loadingMessage?: string
    errorTitle?: string
    emptyTitle?: string
    emptyDescription?: string
    emptyIcon?: string
    retry?: () => void
  }>(),
  {
    loading: false,
    error: null,
    empty: false,
    loadingMessage: '加载中…',
    emptyIcon: 'search',
  },
)
</script>

<template>
  <LoadingCard v-if="loading" :message="loadingMessage" />

  <template v-else-if="error">
    <slot name="error" :error="error" :retry="retry">
      <ErrorCard :title="errorTitle" :message="error" :retry="retry" />
    </slot>
  </template>

  <template v-else-if="empty">
    <slot name="empty">
      <EmptyState
        :title="emptyTitle"
        :description="emptyDescription"
        :icon="emptyIcon"
      />
    </slot>
  </template>

  <slot v-else />
</template>
