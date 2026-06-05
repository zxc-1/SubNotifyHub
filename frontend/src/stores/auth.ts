// stores/auth.ts —— 登录态
// 实际登录调用走 features/auth/api.ts；这里只保存状态

import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useAuthStore = defineStore('auth', () => {
  const user = ref(window.__APP_CONFIG__?.user ?? null)
  // 初始/默认密码未改时为 true(由后端 app_config 注入);为 true 时路由守卫强制停留改密页。
  const mustChangePassword = ref<boolean>(window.__APP_CONFIG__?.must_change_password === true)

  const isLoggedIn = computed(() => user.value !== null)

  function setUser(u: typeof user.value): void {
    user.value = u
  }

  function setMustChangePassword(v: boolean): void {
    mustChangePassword.value = v
  }

  function logout(): void {
    user.value = null
    mustChangePassword.value = false
  }

  return { user, mustChangePassword, isLoggedIn, setUser, setMustChangePassword, logout }
})
