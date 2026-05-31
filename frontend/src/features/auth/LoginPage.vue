<script setup lang="ts">
import { ref, onMounted, computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import CinematicIntro from './components/CinematicIntro.vue'
import { useAuthStore } from '@/stores/auth'
import { useAuthApi } from './api'
import './cinematic.css'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const auth = useAuthStore()
const authApi = useAuthApi()

const username = ref('admin')
const password = ref('')
const showPw = ref(false)
const submitting = ref(false)
const errorMsg = ref('')
const errorShake = ref(false)
const userInputRef = ref<HTMLInputElement | null>(null)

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

function onIntroReady(): void {
  void nextTick(() => {
    const active = document.activeElement
    if (active instanceof HTMLElement && active !== document.body && active !== document.documentElement) return
    userInputRef.value?.focus()
  })
}

function triggerShake(): void {
  errorShake.value = false
  void nextTick(() => {
    errorShake.value = true
    window.setTimeout(() => { errorShake.value = false }, 500)
  })
}

async function onSubmit(): Promise<void> {
  if (submitting.value) return
  errorMsg.value = ''
  const u = username.value.trim()
  const p = password.value.trim()
  if (!u) { errorMsg.value = '请输入用户名'; triggerShake(); return }
  if (!p) { errorMsg.value = '请输入密码'; triggerShake(); return }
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
    triggerShake()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <CinematicIntro variant="login" title="SUBNOTIFYHUB" subtitle="A SUBSCRIPTION OVERTURE" @ready="onIntroReady">
    <section
      class="cm-card"
      :class="{ 'is-entered': true, 'is-error': errorShake }"
      data-variant="login"
      role="dialog"
      aria-label="管理员登录"
    >
      <header class="cm-card__head">
        <img class="cm-card__logo" src="/static/img/icon.png" alt="SubNotifyHub" width="56" height="56" />
        <p class="cm-card__wordmark">SUBNOTIFYHUB</p>
        <h1 class="cm-card__title">管理员登录</h1>
        <p class="cm-card__desc">登录后进入媒体订阅控制中心</p>
      </header>

      <p v-if="errorMsg" class="cm-alert" role="alert">{{ errorMsg }}</p>

      <form class="cm-form" @submit.prevent="onSubmit" novalidate>
        <div class="cm-field">
          <label class="cm-label" for="cm-login-user">用户名</label>
          <div class="cm-input-wrap">
            <input
              id="cm-login-user"
              ref="userInputRef"
              v-model.trim="username"
              class="cm-input"
              type="text"
              autocomplete="username"
              placeholder="admin"
              spellcheck="false"
              :disabled="submitting"
            />
          </div>
        </div>

        <div class="cm-field">
          <label class="cm-label" for="cm-login-pw">密码</label>
          <div class="cm-input-wrap">
            <input
              id="cm-login-pw"
              v-model="password"
              :type="showPw ? 'text' : 'password'"
              class="cm-input has-eye"
              autocomplete="current-password"
              placeholder="请输入密码"
              :disabled="submitting"
              @keydown.enter.prevent="onSubmit"
            />
            <button
              type="button"
              class="cm-eye"
              :aria-label="showPw ? '隐藏密码' : '显示密码'"
              @click="showPw = !showPw"
            >
              <Icon :name="showPw ? 'eye-off' : 'eye'" :size="18" />
            </button>
          </div>
        </div>

        <button type="submit" class="cm-btn" :disabled="submitting">
          {{ submitting ? '登录中…' : '登录' }}
        </button>

        <RouterLink class="cm-link" to="/password">忘记/重置密码</RouterLink>
      </form>

      <p class="cm-hint">
        默认账号 <b>admin</b> · 默认密码 <b>admin</b>，登录后请立即修改
      </p>
    </section>
  </CinematicIntro>
</template>
