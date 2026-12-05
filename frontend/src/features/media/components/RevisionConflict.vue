<script setup lang="ts">
// features/media/components/RevisionConflict.vue —— 保存时版本冲突（409 REVISION_CONFLICT）
// 草稿保留在页面上；列出服务端变了的字段，由用户决定重新读取（放弃草稿）还是按新版本覆盖。
defineProps<{ fields: string[]; busy?: boolean }>()
defineEmits<{ reload: []; overwrite: [] }>()
</script>

<template>
  <div class="m-conflict" role="alert">
    <div class="m-conflict-text">
      <strong>已被其他操作修改</strong>
      <span v-if="fields.length > 0">服务端改动了：</span>
      <span v-else>服务端的版本已经变了。</span>
      <code v-for="f in fields" :key="f" class="m-conflict-field">{{ f }}</code>
    </div>
    <div class="m-conflict-actions">
      <button
        type="button"
        class="m-btn m-btn-sm m-btn-glass"
        data-action="reload"
        :disabled="busy"
        @click="$emit('reload')"
      >
        放弃我的修改，重新读取
      </button>
      <button
        type="button"
        class="m-btn m-btn-sm"
        data-action="overwrite"
        :disabled="busy"
        @click="$emit('overwrite')"
      >
        按新版本保存我的修改
      </button>
    </div>
  </div>
</template>

<style scoped>
.m-conflict {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--state-error) 36%, transparent);
  background: color-mix(in srgb, var(--state-error) 7%, transparent);
  font-size: 13px;
  color: var(--m-text-2);
}
.m-conflict-text {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.m-conflict-text strong {
  color: var(--state-error);
}
.m-conflict-field {
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--m-fill-2);
  font-size: 12px;
}
.m-conflict-actions {
  display: flex;
  gap: 8px;
}
</style>
