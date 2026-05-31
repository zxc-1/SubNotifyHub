<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import CinematicIntro from './components/CinematicIntro.vue'
import PwdStrength from './components/PwdStrength.vue'
import { useAuthApi } from './api'
import { useAuthStore } from '@/stores/auth'
import './cinematic.css'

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
const errorShake = ref(false)
const curPwRef = ref<HTMLInputElement | null>(null)
const newPwRef = ref<HTMLInputElement | null>(null)

const userName = computed(() => auth.user?.name ?? '管理员')

function onIntroReady(): void {
  void nextTick(() => {
    const active = document.activeElement
    if (active instanceof HTMLElement && active !== document.body && active !== document.documentElement) return
    if (mustChange.value) newPwRef.value?.focus()
    else curPwRef.value?.focus()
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
  const np = newPw.value.trim()
  const np2 = newPw2.value.trim()
  const cur = currentPw.value.trim()

  if (np.length < 8) { errorMsg.value = '新密码至少 8 位'; triggerShake(); return }
  if (np !== np2) { errorMsg.value = '两次输入的新密码不一致'; triggerShake(); return }
  if (!mustChange.value && !cur) { errorMsg.value = '请输入当前密码'; triggerShake(); return }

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
    triggerShake()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <CinematicIntro
    variant="password"
    :title="mustChange ? 'CLASSIFIED' : 'SECURE CHANNEL'"
    subtitle="RESET CREDENTIALS · 安全通道"
    @ready="onIntroReady"
  >
    <section
      class="cm-card"
      :class="{ 'is-entered': true, 'is-error': errorShake }"
      data-variant="password"
      role="dialog"
      aria-label="修改密码"
    >
      <header class="cm-card__head">
        <img class="cm-card__logo" src="/static/img/icon.png" alt="SubNotifyHub" width="56" height="56" />
        <p class="cm-card__wordmark">SECURE CHANNEL · 安全通道</p>
        <h1 class="cm-card__title">{{ mustChange ? '设置新密码' : '修改密码' }}</h1>
        <p class="cm-card__desc">
          {{ mustChange ? '首次登录需设置新密码' : `当前用户：${userName}` }}
        </p>
      </header>

      <p v-if="errorMsg" class="cm-alert" role="alert">{{ errorMsg }}</p>

      <form class="cm-form" @submit.prevent="onSubmit" novalidate>
        <div v-if="!mustChange" class="cm-field">
          <label class="cm-label" for="cm-pw-cur">当前密码</label>
          <div class="cm-input-wrap">
            <input
              id="cm-pw-cur"
              ref="curPwRef"
              v-model="currentPw"
              :type="showPw ? 'text' : 'password'"
              class="cm-input has-eye"
              autocomplete="current-password"
              placeholder="请输入当前密码"
              :disabled="submitting"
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

        <div class="cm-field">
          <label class="cm-label" for="cm-pw-new">新密码</label>
          <div class="cm-input-wrap">
            <input
              id="cm-pw-new"
              ref="newPwRef"
              v-model="newPw"
              :type="showPw ? 'text' : 'password'"
              class="cm-input has-eye"
              autocomplete="new-password"
              placeholder="至少 8 位"
              :disabled="submitting"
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
          <PwdStrength :password="newPw" style="margin-top: 10px" />
        </div>

        <div class="cm-field">
          <label class="cm-label" for="cm-pw-confirm">确认新密码</label>
          <div class="cm-input-wrap">
            <input
              id="cm-pw-confirm"
              v-model="newPw2"
              :type="showPw ? 'text' : 'password'"
              class="cm-input"
              autocomplete="new-password"
              placeholder="再次输入新密码"
              :disabled="submitting"
              @keydown.enter.prevent="onSubmit"
            />
          </div>
        </div>

        <button type="submit" class="cm-btn" :disabled="submitting">
          {{ submitting ? '提交中…' : '确认修改' }}
        </button>

        <RouterLink v-if="!mustChange" class="cm-link" to="/login">← 返回登录</RouterLink>
      </form>

      <p class="cm-hint">至少 8 位，建议混合<b>字母</b>、<b>数字</b>与<b>符号</b></p>
    </section>
  </CinematicIntro>
</template>
