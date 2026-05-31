<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import GlassIntro from './components/GlassIntro.vue'
import { useAuthStore } from '@/stores/auth'
import { useAuthApi } from './api'
import './modern.css'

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
  <GlassIntro />
  <div class="modern-auth-wrap">
    <!-- 左侧：3D 网格 + 动态光效 -->
    <div class="modern-left">
      <div class="modern-grid-bg"></div>
      <div class="modern-glow modern-glow-1"></div>
      <div class="modern-glow modern-glow-2"></div>

      <div class="modern-particles">
        <div
          v-for="i in 30"
          :key="i"
          class="modern-particle"
          :style="{
            left: Math.random() * 100 + '%',
            animationDelay: Math.random() * 15 + 's',
            animationDuration: (15 + Math.random() * 10) + 's'
          }"
        ></div>
      </div>

      <div class="modern-brand">
        <img
          class="modern-brand-logo"
          src="/static/img/icon.png"
          alt="SubNotifyHub"
          width="120"
          height="120"
        />
        <h1 class="modern-brand-title">SubNotifyHub</h1>
        <p class="modern-brand-subtitle">YOUR MEDIA HUB</p>
      </div>
    </div>

    <!-- 右侧：登录表单 -->
    <div class="modern-right">
      <div class="modern-form-container" role="dialog" aria-label="管理员登录">
        <header class="modern-form-header">
          <h2 class="modern-form-title">管理员登录</h2>
          <p class="modern-form-desc">登录后进入管理后台</p>
        </header>

        <div v-if="errorMsg" class="modern-alert">{{ errorMsg }}</div>

        <form class="modern-form" @submit.prevent="onSubmit">
          <div class="modern-field">
            <label class="modern-label">用户名</label>
            <input
              v-model.trim="username"
              class="modern-input"
              type="text"
              autocomplete="username"
              placeholder="admin"
              spellcheck="false"
            />
          </div>

          <div class="modern-field">
            <label class="modern-label">密码</label>
            <div class="modern-pw-wrap">
              <input
                v-model="password"
                :type="showPw ? 'text' : 'password'"
                class="modern-input"
                autocomplete="current-password"
                placeholder="请输入密码"
                @keydown.enter.prevent="onSubmit"
              />
              <button
                type="button"
                class="modern-pw-eye"
                :aria-label="showPw ? '隐藏密码' : '显示密码'"
                @click="showPw = !showPw"
              >
                <Icon :name="showPw ? 'eye-off' : 'eye'" :size="18" />
              </button>
            </div>
          </div>

          <label class="modern-remember">
            <input v-model="remember" type="checkbox" />
            <span>保持登录 7 天</span>
          </label>

          <button type="submit" class="modern-btn" :disabled="submitting">
            {{ submitting ? '登录中…' : '登录' }}
          </button>

          <RouterLink class="modern-link" to="/password">忘记/重置密码</RouterLink>
        </form>

        <div class="modern-hint">
          默认账号：<b>admin</b> / 默认密码：<b>admin</b>（首次登录后请立即修改）
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 所有样式已移至 modern.css */
</style>
