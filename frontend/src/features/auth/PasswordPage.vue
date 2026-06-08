<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import WarpIntro from './components/WarpIntro.vue'
import SparkAuthShell from './SparkAuthShell.vue'
import PwdStrength from './components/PwdStrength.vue'
import { useAuthApi } from './api'
import { useAuthStore } from '@/stores/auth'
import { useTheme } from '@/composables/useTheme'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const authApi = useAuthApi()
const auth = useAuthStore()
const { skin } = useTheme()

// 按皮肤选外壳(契约一致,见 LoginPage)
const shell = computed(() => (skin.value === 'spark' ? SparkAuthShell : WarpIntro))

const mustChange = computed(() => String(route.query.must ?? '') === '1')

const currentPw = ref('')
const newPw = ref('')
const newPw2 = ref('')
const showPw = ref(false)
const submitting = ref(false)
const errorMsg = ref('')
const errorShake = ref(false)
const curPwRef = ref<HTMLInputElement | null>(null)
const newPwRef = ref<HTMLInputElement | null>(null)

const userName = computed(() => auth.user?.name ?? '管理员')
const tagText = computed(() =>
  mustChange.value ? '首次登录需设置新密码' : `修改密码 · 当前用户 ${userName.value}`,
)

function onIntroReady(): void {
  void nextTick(() => {
    const active = document.activeElement
    if (
      active instanceof HTMLElement &&
      active !== document.body &&
      active !== document.documentElement
    )
      return
    if (mustChange.value) newPwRef.value?.focus()
    else curPwRef.value?.focus()
  })
}

function triggerShake(): void {
  errorShake.value = false
  void nextTick(() => {
    errorShake.value = true
    window.setTimeout(() => {
      errorShake.value = false
    }, 500)
  })
}

async function onSubmit(): Promise<void> {
  if (submitting.value) return
  errorMsg.value = ''
  const np = newPw.value.trim()
  const np2 = newPw2.value.trim()
  const cur = currentPw.value.trim()

  if (np.length < 8) {
    errorMsg.value = '新密码至少 8 位'
    triggerShake()
    return
  }
  if (np !== np2) {
    errorMsg.value = '两次输入的新密码不一致'
    triggerShake()
    return
  }
  if (!mustChange.value && !cur) {
    errorMsg.value = '请输入当前密码'
    triggerShake()
    return
  }

  submitting.value = true
  try {
    await authApi.changePassword({
      new_password: np,
      current_password: mustChange.value ? undefined : cur,
    })
    auth.setMustChangePassword(false)
    toast.success('密码已更新')
    await router.replace('/dashboard')
  } catch (err) {
    const msg = err instanceof Error ? err.message : '修改失败'
    if (msg === 'NEW_PASSWORD_TOO_SHORT') errorMsg.value = '新密码至少 8 位'
    else if (msg === 'CURRENT_PASSWORD_REQUIRED') errorMsg.value = '当前密码不能为空'
    else if (msg === 'CURRENT_PASSWORD_INVALID') errorMsg.value = '当前密码错误'
    else errorMsg.value = msg
    triggerShake()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <component :is="shell" variant="password" :tag="tagText" @ready="onIntroReady">
    <section class="panel" :class="{ 'is-error': errorShake }" role="dialog" aria-label="修改密码">
      <p v-if="errorMsg" class="alert" role="alert">{{ errorMsg }}</p>

      <form @submit.prevent="onSubmit" novalidate>
        <div v-if="!mustChange" class="field">
          <span class="ic-l" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <rect x="4" y="11" width="16" height="9" rx="2" />
              <path d="M8 11V8a4 4 0 0 1 8 0v3" />
            </svg>
          </span>
          <input
            ref="curPwRef"
            v-model="currentPw"
            :type="showPw ? 'text' : 'password'"
            class="input has-eye"
            autocomplete="current-password"
            placeholder="当前密码"
            aria-label="当前密码"
            :disabled="submitting"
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

        <div class="field">
          <span class="ic-l" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <rect x="4" y="11" width="16" height="9" rx="2" />
              <path d="M8 11V8a4 4 0 0 1 8 0v3" />
            </svg>
          </span>
          <input
            ref="newPwRef"
            v-model="newPw"
            :type="showPw ? 'text' : 'password'"
            class="input has-eye"
            autocomplete="new-password"
            placeholder="新密码（至少 8 位）"
            aria-label="新密码"
            :disabled="submitting"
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

        <PwdStrength :password="newPw" style="margin: -4px 2px 14px" />

        <div class="field">
          <span class="ic-l" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M20 6 9 17l-5-5" /></svg>
          </span>
          <input
            v-model="newPw2"
            :type="showPw ? 'text' : 'password'"
            class="input"
            autocomplete="new-password"
            placeholder="确认新密码"
            aria-label="确认新密码"
            :disabled="submitting"
            @keydown.enter.prevent="onSubmit"
          />
        </div>

        <button type="submit" class="btn" :disabled="submitting">
          <svg class="bic" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>
          {{ submitting ? '提交中…' : '确认修改' }} <span class="arr" aria-hidden="true">→</span>
        </button>

        <div v-if="!mustChange" class="row">
          <RouterLink class="link" to="/login">← 返回登录</RouterLink>
        </div>
      </form>

      <p class="hint">至少 8 位，建议混合<b>字母</b>、<b>数字</b>与<b>符号</b></p>
    </section>
  </component>
</template>
