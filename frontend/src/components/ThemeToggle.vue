<script setup lang="ts">
// components/ThemeToggle.vue —— 主题切换按钮
import { computed } from 'vue'
import { useTheme } from '@/composables/useTheme'
import IconButton from './IconButton.vue'

const { theme, toggleTheme } = useTheme()

const icon = computed(() => (theme.value === 'dark' ? 'sun' : 'moon'))
const label = computed(() =>
  theme.value === 'dark' ? '切换到亮色主题' : '切换到暗色主题',
)
</script>

<template>
  <IconButton :icon="icon" :aria-label="label" :title="label" @click="toggleTheme" />
</template>
