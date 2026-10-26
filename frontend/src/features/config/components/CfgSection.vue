<script setup lang="ts">
// features/config/components/CfgSection.vue —— 设置分区
// collapsible 时是 <details class="svc-section">：标题行右侧显示当前取值摘要，不展开也能看出配了什么。
// 不折叠时是普通 <section>。

interface Props {
  title: string
  meta?: string
  collapsible?: boolean
  open?: boolean
}
withDefaults(defineProps<Props>(), { meta: '', collapsible: true, open: false })
</script>

<template>
  <details v-if="collapsible" class="svc-section cfg-sec" :open="open">
    <summary>
      <span class="cfg-sec-title">{{ title }}</span>
      <span v-if="meta" class="cfg-sec-meta">{{ meta }}</span>
    </summary>
    <div class="cfg-sec-body"><slot /></div>
  </details>
  <section v-else class="svc-section cfg-sec">
    <div class="cfg-sec-head">
      <h3 class="cfg-sec-title">{{ title }}</h3>
      <span v-if="meta" class="cfg-sec-meta">{{ meta }}</span>
    </div>
    <div class="cfg-sec-body"><slot /></div>
  </section>
</template>
