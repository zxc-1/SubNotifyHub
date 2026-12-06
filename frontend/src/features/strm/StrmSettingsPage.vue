<script setup lang="ts">
// features/strm/StrmSettingsPage.vue —— STRM 设置页（/admin/strm/settings）
// STRM 不可用时也能改设置（例如还没核验网盘账号）：外壳只提示原因，不挡内容。
import StrmGate from './components/StrmGate.vue'
import StrmSettings from './components/StrmSettings.vue'
</script>

<template>
  <StrmGate soft>
    <StrmSettings />
  </StrmGate>
</template>
