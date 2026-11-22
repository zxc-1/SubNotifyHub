<script setup lang="ts">
// features/hotlist/components/RuleTags.vue —— 规则 chip 行（订阅货架、规则预览、应用默认规则共用）
// chip 由 hotlistView.ruleTags / subscriptionTags 生成：中性色、值加粗；后端不读的旧字段划线并标「不生效」。
import type { RuleTag } from '../hotlistView'

defineProps<{ tags: RuleTag[] }>()
</script>

<template>
  <ul class="hl-rule-tags" aria-label="规则">
    <li v-for="(t, i) in tags" :key="i" class="m-tag hl-rule-tag" :class="{ 'is-off': t.off, 'is-none': t.none }" :title="t.title">
      <span class="hl-rule-text">
        <span v-if="t.label">{{ t.label }}</span>
        <b v-if="t.value">{{ t.value }}</b>
        <span v-if="t.suffix">{{ t.suffix }}</span>
      </span>
      <em v-if="t.off">不生效</em>
      <span v-if="t.off && t.title" class="sr-only">：{{ t.title }}</span>
    </li>
  </ul>
</template>

<style scoped>
.hl-rule-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
/* 文字分段之间用 gap 留空：模板里不写空格，避免中文之间多出空白 */
.hl-rule-text {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
}
.hl-rule-tag.is-none {
  color: var(--m-text-3);
  border-style: dashed;
}
.hl-rule-tag.is-off .hl-rule-text {
  color: var(--m-text-3);
  text-decoration: line-through;
  text-decoration-color: color-mix(in srgb, var(--m-text-3) 70%, transparent);
}
.hl-rule-tag.is-off .hl-rule-text b {
  color: var(--m-text-3);
  font-weight: 500;
}
.hl-rule-tag em {
  font-style: normal;
  font-size: var(--fs-xs);
  color: var(--state-warning);
}
</style>
