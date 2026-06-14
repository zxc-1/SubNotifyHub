<script setup lang="ts">
// components/CardShell.vue —— dedup 卡片外壳（.dedup-card 壳 + header[title+actions] + body）
// 收敛重复结构：5+ 组件（NotifyCard/ScheduleCard/ConfigForm/TemplatesGrid）+ DataTable 共用。
//
// 设计边界：
// - 纯结构外壳，渲染于调用方 .legacy-page-dedup 内，命名空间 CSS（.dedup-card*）正常命中。
// - 仅含 title / actions / 默认(body) 三个插槽；不持有任何业务状态。
// - bodyPadding=false 时 body 用 padding:0（表格场景）；默认带内边距（内容卡场景）。
withDefaults(
  defineProps<{
    /** body 是否带默认内边距；表格类传 false（padding:0） */
    bodyPadding?: boolean
  }>(),
  { bodyPadding: true },
)
</script>

<template>
  <div class="dedup-card">
    <div class="dedup-card-header">
      <div class="dedup-card-title"><slot name="title" /></div>
      <div class="dedup-card-actions"><slot name="actions" /></div>
    </div>
    <div class="dedup-card-body" :style="bodyPadding ? undefined : { padding: 0 }">
      <slot />
    </div>
  </div>
</template>
