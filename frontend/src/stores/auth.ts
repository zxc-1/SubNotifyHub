// stores/auth.ts —— 登录态
// 实际登录调用走 features/auth/api.ts；这里只保存状态

import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useAuthStore = defineStore('auth', () => {
  const user = ref(window.__APP_CONFIG__?.user ?? null)

  const isLoggedIn = computed(() => user.value !== null)

  function setUser(u: typeof user.value): void {
    user.value = u
  }

  function logout(): void {
    user.value = null
  }

  return { user, isLoggedIn, setUser, logout }
})
