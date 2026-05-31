<script setup lang="ts">
// features/auth/PasswordPage.vue —— 修改/重置密码

import { ref, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import AuthLayout from './components/AuthLayout.vue'
import PwdStrength from './components/PwdStrength.vue'
import { useAuthApi } from './api'
import { useAuthStore } from '@/stores/auth'
import './auth.css'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const authApi = useAuthApi()
const auth = useAuthStore()

const mustChange = computed(() => String(route.query.must ?? '') === '1')

const currentPw = ref('')
const newPw = ref('')
const newPw2 = ref('')
const showPw = ref(false)
const submitting = ref(false)
const errorMsg = ref('')

const userName = computed(() => auth.user?.name ?? '管理员')

async function onSubmit(): Promise<void> {
  if (submitting.value) return
  errorMsg.value = ''
  const np = newPw.value.trim()
  const np2 = newPw2.value.trim()
  const cur = currentPw.value.trim()

  if (np.length < 8) {
    errorMsg.value = '新密码至少 8 位'
    return
  }
  if (np !== np2) {
    errorMsg.value = '两次输入的新密码不一致'
    return
  }
  if (!mustChange.value && !cur) {
    errorMsg.value = '请输入当前密码'
    return
  }

  submitting.value = true
  try {
    await authApi.changePassword({
      new_password: np,
      current_password: mustChange.value ? undefined : cur,
    })
    toast.success('密码已更新')
    await router.replace('/dashboard')
  } catch (err) {
    const msg = err instanceof Error ? err.message : '修改失败'
    if (msg === 'NEW_PASSWORD_TOO_SHORT') errorMsg.value = '新密码至少 8 位'
    else if (msg === 'CURRENT_PASSWORD_REQUIRED') errorMsg.value = '当前密码不能为空'
    else if (msg === 'CURRENT_PASSWORD_INVALID') errorMsg.value = '当前密码错误'
    else errorMsg.value = msg
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <AuthLayout>
    <section class="auth-card" role="dialog" aria-label="修改密码">
      <header class="auth-brand">
        <img
          class="auth-logo"
          :src="`/static/img/icon.png`"
          alt="SubNotifyHub"
          width="56"
          height="56"
        />
        <div class="auth-title">
          <div class="app">修改密码</div>
          <div v-if="mustChange" class="sub">检测到你需要修改初始密码</div>
          <div v-else class="sub">账号：{{ userName }}</div>
        </div>
      </header>

      <p v-if="errorMsg" class="auth-alert">{{ errorMsg }}</p>

      <form class="auth-form" @submit.prevent="onSubmit">
        <label v-if="!mustChange" class="auth-label">
          <span>当前密码</span>
          <div class="auth-pw-wrap">
            <input
              v-model="currentPw"
              :type="showPw ? 'text' : 'password'"
              class="auth-input"
              autocomplete="current-password"
              placeholder="请输入当前密码"
            />
          </div>
        </label>

        <label class="auth-label">
          <span>新密码</span>
          <div class="auth-pw-wrap">
            <input
              v-model="newPw"
              :type="showPw ? 'text' : 'password'"
              class="auth-input"
              autocomplete="new-password"
              placeholder="至少 8 位"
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
          <!-- 密码强度指示器 -->
          <PwdStrength :password="newPw" :min-length="8" />
        </label>

        <label class="auth-label">
          <span>确认新密码</span>
          <input
            v-model="newPw2"
            :type="showPw ? 'text' : 'password'"
            class="auth-input"
            autocomplete="new-password"
            placeholder="再次输入新密码"
          />
        </label>

        <button type="submit" class="auth-btn-primary" :disabled="submitting">
          {{ submitting ? '保存中…' : '保存新密码' }}
        </button>

        <footer class="auth-footer">
          <RouterLink v-if="!mustChange" class="auth-link" to="/dashboard">返回</RouterLink>
        </footer>
      </form>
    </section>
  </AuthLayout>
</template>

<style scoped>
/* 所有样式已移至 auth.css */
</style>
