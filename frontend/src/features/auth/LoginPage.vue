<script setup lang="ts">
// features/auth/LoginPage.vue —— 登录页（无外壳布局；layout: 'blank'）

import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import AuthLayout from './components/AuthLayout.vue'
import { useAuthStore } from '@/stores/auth'
import { useAuthApi } from './api'
import './auth.css'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const auth = useAuthStore()
const authApi = useAuthApi()

const username = ref('admin')
const password = ref('')
const remember = ref(true)
const showPw = ref(false)
const submitting = ref(false)
const errorMsg = ref('')

const redirectTo = computed(() => {
  const q = route.query.redirect
  if (typeof q === 'string' && q.startsWith('/')) return q
  return '/dashboard'
})

onMounted(() => {
  // 已登录则直接跳走
  if (auth.isLoggedIn) {
    void router.replace(redirectTo.value)
  }
})

async function onSubmit(): Promise<void> {
  if (submitting.value) return
  errorMsg.value = ''
  const u = username.value.trim()
  const p = password.value.trim()
  if (!u) {
    errorMsg.value = '请输入用户名'
    return
  }
  if (!p) {
    errorMsg.value = '请输入密码'
    return
  }
  submitting.value = true
  try {
    const res = await authApi.login({ username: u, password: p })
    auth.setUser({ name: u })
    toast.success('登录成功')
    if (res.must_change_password) {
      await router.replace({ path: '/password', query: { must: '1' } })
    } else {
      await router.replace(redirectTo.value)
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '登录失败'
    errorMsg.value = msg === 'invalid credentials' ? '用户名或密码错误' : msg
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <AuthLayout>
    <section class="auth-card" role="dialog" aria-label="管理员登录">
      <header class="auth-brand">
        <img
          class="auth-logo"
          :src="`/static/img/icon.png`"
          alt="SubNotifyHub"
          width="56"
          height="56"
        />
        <div class="auth-title">
          <div class="app">SubNotifyHub Admin</div>
          <div class="sub">登录后进入管理后台</div>
        </div>
      </header>

      <p v-if="errorMsg" class="auth-alert">{{ errorMsg }}</p>

      <form class="auth-form" @submit.prevent="onSubmit">
        <label class="auth-label">
          <span>用户名</span>
          <input
            v-model.trim="username"
            class="auth-input"
            type="text"
            autocomplete="username"
            placeholder="admin"
            spellcheck="false"
          />
        </label>

        <label class="auth-label">
          <span>密码</span>
          <div class="auth-pw-wrap">
            <input
              v-model="password"
              :type="showPw ? 'text' : 'password'"
              class="auth-input"
              autocomplete="current-password"
              placeholder="请输入密码"
              @keydown.enter.prevent="onSubmit"
            />
            <button
              type="button"
              class="auth-pw-eye"
              :aria-label="showPw ? '隐藏密码' : '显示密码'"
              @click="showPw = !showPw"
            >
              <Icon :name="showPw ? 'eye-off' : 'eye'" :size="18" />
            </button>
          </div>
        </label>

        <label class="auth-remember">
          <input v-model="remember" type="checkbox" />
          <span>保持登录 7 天</span>
        </label>

        <button type="submit" class="auth-btn-primary" :disabled="submitting">
          {{ submitting ? '登录中…' : '登录' }}
        </button>

        <footer class="auth-footer">
          <RouterLink class="auth-link" to="/password">忘记/重置密码</RouterLink>
        </footer>
      </form>

      <div class="auth-hint">
        <div>默认账号：<b>admin</b>（如你未改过）</div>
        <div>首次初始化默认密码：<b>admin</b>（建议登录后立刻修改）</div>
      </div>
    </section>
  </AuthLayout>
</template>

<style scoped>
/* 所有样式已移至 auth.css */
</style>
