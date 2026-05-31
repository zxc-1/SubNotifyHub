<script setup lang="ts">
// components/UserMenu.vue —— 用户头像下拉
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useAuthStore } from '@/stores/auth'
import Icon from './Icon.vue'
import { useAuthApi } from '@/features/auth/api'

const auth = useAuthStore()
const authApi = useAuthApi()
const open = ref(false)
const rootRef = ref<HTMLElement | null>(null)

function toggle(): void {
  open.value = !open.value
}

function onDocClick(e: MouseEvent): void {
  if (!rootRef.value) return
  if (!rootRef.value.contains(e.target as Node)) open.value = false
}

onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

async function logout(): Promise<void> {
  open.value = false
  try {
    await authApi.logout()
  } catch {
    /* ignore */
  }
  auth.logout()
  window.location.href = '/login'
}
</script>

<template>
  <div ref="rootRef" class="user-menu">
    <button class="user-btn" type="button" :aria-expanded="open" @click="toggle">
      <Icon name="user" :size="16" />
      <span class="user-name">{{ auth.user?.name ?? '账号' }}</span>
    </button>
    <Transition name="dropdown">
      <div v-if="open" class="user-dropdown" role="menu">
        <router-link to="/password" class="dropdown-item" role="menuitem" @click="open = false">
          修改密码
        </router-link>
        <button class="dropdown-item" type="button" role="menuitem" @click="logout">
          退出登录
        </button>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.user-menu {
  position: relative;
}
.user-btn {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 32px;
  padding: 0 var(--space-3);
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  color: var(--text);
}
.user-btn:hover {
  background: var(--surface-2);
}
.user-name {
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.user-dropdown {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  min-width: 160px;
  background: var(--glass-bg-strong);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-md);
  padding: var(--space-1);
  z-index: var(--z-popover);
}
.dropdown-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text);
  cursor: pointer;
}
.dropdown-item:hover {
  background: var(--surface-2);
}

.dropdown-enter-active,
.dropdown-leave-active {
  transition: all var(--motion-fast) var(--easing);
}
.dropdown-enter-from,
.dropdown-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
</style>
