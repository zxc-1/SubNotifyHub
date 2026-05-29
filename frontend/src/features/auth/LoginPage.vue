<script setup lang="ts">
// features/auth/LoginPage.vue —— 登录页（无外壳布局；layout: 'blank'）

import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import Button from '@/components/Button.vue'
import { useAuthStore } from '@/stores/auth'
import { useAuthApi } from './api'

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
  <div class="login-wrap">
    <section class="login-card" role="dialog" aria-label="管理员登录">
      <header class="brand">
        <img class="logo" :src="`/static/img/icon.png`" alt="SubNotifyHub" width="44" height="44" />
        <div class="title">
          <div class="app">SubNotifyHub Admin</div>
          <div class="sub">登录后进入管理后台</div>
        </div>
      </header>

      <p v-if="errorMsg" class="alert">{{ errorMsg }}</p>

      <form class="form" @submit.prevent="onSubmit">
        <label class="f-label">
          <span>用户名</span>
          <input
            v-model.trim="username"
            class="f-input"
            type="text"
            autocomplete="username"
            placeholder="admin"
            spellcheck="false"
          />
        </label>

        <label class="f-label">
          <span>密码</span>
          <div class="pw-wrap">
            <input
              v-model="password"
              :type="showPw ? 'text' : 'password'"
              class="f-input"
              autocomplete="current-password"
              placeholder="请输入密码"
              @keydown.enter.prevent="onSubmit"
            />
            <button
              type="button"
              class="pw-eye"
              :aria-label="showPw ? '隐藏密码' : '显示密码'"
              @click="showPw = !showPw"
            >
              <Icon :name="showPw ? 'eye-off' : 'eye'" :size="16" />
            </button>
          </div>
        </label>

        <label class="remember">
          <input v-model="remember" type="checkbox" />
          <span>保持登录 7 天</span>
        </label>

        <Button type="submit" variant="primary" :disabled="submitting" :full-width="true">
          {{ submitting ? '登录中…' : '登录' }}
        </Button>

        <footer class="foot">
          <RouterLink class="link" to="/password">忘记/重置密码</RouterLink>
        </footer>
      </form>

      <div class="hint">
        <div>默认账号：<b>admin</b>（如你未改过）</div>
        <div>首次初始化默认密码：<b>admin</b>（建议登录后立刻修改）</div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.login-wrap {
  min-height: 100dvh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: var(--bg);
}
.login-card {
  width: 100%;
  max-width: 420px;
  padding: 28px;
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg, 16px);
  box-shadow: var(--shadow-lg, 0 12px 32px rgba(0, 0, 0, 0.3));
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.brand {
  display: flex;
  align-items: center;
  gap: 12px;
}
.logo {
  width: 44px;
  height: 44px;
  border-radius: 12px;
}
.title .app {
  font-size: 18px;
  font-weight: 600;
}
.title .sub {
  margin-top: 2px;
  font-size: 12px;
  color: var(--text-muted);
}
.alert {
  margin: 0;
  padding: 8px 12px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--state-error, #d24) 12%, transparent);
  color: var(--state-error, #d24);
  font-size: 12px;
}
.form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.f-label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--text-muted);
}
.f-input {
  padding: 10px 12px;
  background: var(--surface-2, var(--surface-1));
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text);
  font-size: 13px;
}
.f-input:focus {
  outline: none;
  border-color: var(--accent);
}
.pw-wrap {
  position: relative;
}
.pw-wrap .f-input {
  width: 100%;
  padding-right: 38px;
}
.pw-eye {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  border: 0;
  color: var(--text-muted);
  cursor: pointer;
  border-radius: 6px;
}
.pw-eye:hover {
  color: var(--text);
  background: color-mix(in srgb, var(--text-muted) 14%, transparent);
}
.remember {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-muted);
}
.foot {
  display: flex;
  justify-content: flex-end;
}
.link {
  color: var(--accent);
  font-size: 12px;
  text-decoration: none;
}
.link:hover {
  text-decoration: underline;
}
.hint {
  font-size: 11px;
  color: var(--text-muted);
  border-top: 1px dashed var(--border);
  padding-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
</style>
