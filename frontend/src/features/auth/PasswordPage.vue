<script setup lang="ts">
// features/auth/PasswordPage.vue —— 修改/重置密码

import { ref, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import Button from '@/components/Button.vue'
import { useAuthApi } from './api'
import { useAuthStore } from '@/stores/auth'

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
  <div class="login-wrap">
    <section class="login-card" role="dialog" aria-label="修改密码">
      <header class="brand">
        <img class="logo" :src="`/static/img/icon.png`" alt="SubNotifyHub" width="44" height="44" />
        <div class="title">
          <div class="app">修改密码</div>
          <div v-if="mustChange" class="sub">检测到你需要修改初始密码</div>
          <div v-else class="sub">账号：{{ userName }}</div>
        </div>
      </header>

      <p v-if="errorMsg" class="alert">{{ errorMsg }}</p>

      <form class="form" @submit.prevent="onSubmit">
        <label v-if="!mustChange" class="f-label">
          <span>当前密码</span>
          <div class="pw-wrap">
            <input
              v-model="currentPw"
              :type="showPw ? 'text' : 'password'"
              class="f-input"
              autocomplete="current-password"
              placeholder="请输入当前密码"
            />
          </div>
        </label>

        <label class="f-label">
          <span>新密码</span>
          <div class="pw-wrap">
            <input
              v-model="newPw"
              :type="showPw ? 'text' : 'password'"
              class="f-input"
              autocomplete="new-password"
              placeholder="至少 8 位"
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

        <label class="f-label">
          <span>确认新密码</span>
          <input
            v-model="newPw2"
            :type="showPw ? 'text' : 'password'"
            class="f-input"
            autocomplete="new-password"
            placeholder="再次输入新密码"
          />
        </label>

        <Button type="submit" variant="primary" :disabled="submitting" :full-width="true">
          {{ submitting ? '保存中…' : '保存新密码' }}
        </Button>

        <footer class="foot">
          <RouterLink v-if="!mustChange" class="link" to="/dashboard">返回</RouterLink>
        </footer>
      </form>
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
  width: 100%;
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
</style>
