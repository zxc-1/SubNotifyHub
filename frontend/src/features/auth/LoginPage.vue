<script setup lang="ts">
import { ref, onMounted, computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import WarpIntro from './components/WarpIntro.vue'
import { useAuthStore } from '@/stores/auth'
import { useAuthApi } from './api'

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
const helpOpen = ref(false)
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
    auth.setMustChangePassword(res.must_change_password === true)
    toast.success('登录成功')
    if (res.must_change_password) {
      await router.replace({ path: '/password', query: { must: '1' } })
    } else {
      await router.replace(redirectTo.value)
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '登录失败'
    // 处理各种认证失败的错误信息
    if (msg === 'invalid credentials' || msg === 'UNAUTHORIZED' || msg.includes('401')) {
      errorMsg.value = '用户名或密码错误'
    } else {
      errorMsg.value = msg
    }
    triggerShake()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <WarpIntro variant="login" tag="登录进入媒体订阅控制中心" @ready="onIntroReady">
    <section
      class="panel"
      :class="{ 'is-error': errorShake }"
      role="dialog"
      aria-label="管理员登录"
    >
      <p v-if="errorMsg" class="alert" role="alert">{{ errorMsg }}</p>

      <form @submit.prevent="onSubmit" novalidate>
        <div class="field">
          <span class="ic-l" aria-hidden="true">
            <svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></svg>
          </span>
          <input
            ref="userInputRef"
            v-model.trim="username"
            class="input"
            type="text"
            autocomplete="username"
            placeholder="用户名"
            aria-label="用户名"
            spellcheck="false"
            :disabled="submitting"
          />
        </div>

        <div class="field">
          <span class="ic-l" aria-hidden="true">
            <svg viewBox="0 0 24 24"><rect x="4" y="11" width="16" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>
          </span>
          <input
            v-model="password"
            :type="showPw ? 'text' : 'password'"
            class="input has-eye"
            autocomplete="current-password"
            placeholder="密码"
            aria-label="密码"
            :disabled="submitting"
            @keydown.enter.prevent="onSubmit"
          />
          <button
            type="button"
            class="eye"
            :aria-label="showPw ? '隐藏密码' : '显示密码'"
            @click="showPw = !showPw"
          >
            <Icon :name="showPw ? 'eye-off' : 'eye'" :size="18" />
          </button>
        </div>

        <div class="opt-row">
          <button
            type="button"
            class="link link-btn"
            :aria-expanded="helpOpen"
            @click="helpOpen = !helpOpen"
          >
            忘记密码？
          </button>
        </div>

        <button type="submit" class="btn" :disabled="submitting">
          <svg class="bic" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="11" width="16" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>
          {{ submitting ? '登录中…' : '进入控制台' }} <span class="arr" aria-hidden="true">→</span>
        </button>
      </form>

      <div v-if="helpOpen" class="reset-help" role="note">
        <p class="reset-help__title">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 8v4" /><path d="M12 16h.01" /></svg>
          忘记密码怎么办
        </p>
        <p>管理员密码无法在线找回，需在<b>服务器端</b>重置：</p>
        <ol>
          <li>查看初始密码文件 <code>.admin_init_password</code>（与凭据同目录）；</li>
          <li>或删除凭据文件 <code>emby_notifier_admin.json</code> 后重启服务，系统会重新生成初始密码。</li>
        </ol>
        <p class="reset-help__note">登录成功后可在「修改密码」页更新为自定义密码。</p>
      </div>

      <p class="hint">默认账号 <b>admin</b> · 默认密码 <b>admin</b>，登录后请立即修改</p>
    </section>
  </WarpIntro>
</template>
