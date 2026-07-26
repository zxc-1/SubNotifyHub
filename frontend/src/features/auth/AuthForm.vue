<script setup lang="ts">
// features/auth/AuthForm.vue —— 共享登录表单(中性结构)
// 两套皮肤外壳(WarpIntro 深色 / SparkAuthShell 浅色)共用此表单。
// 只负责:字段输入、本地必填校验、错误抖动、密码可见切换、提交事件。
// 登录编排(authApi / router / redirect / must_change_password)留在页面层。

import { ref, nextTick, onMounted } from 'vue'
import Icon from '@/components/Icon.vue'

withDefaults(
  defineProps<{
    error?: string
    submitting?: boolean
  }>(),
  { error: '', submitting: false },
)

const emit = defineEmits<{ (e: 'submit', payload: { username: string; password: string }): void }>()

const username = ref('admin')
const password = ref('')
const showPw = ref(false)
const localError = ref('')
const errorShake = ref(false)
const helpOpen = ref(false)
const userInputRef = ref<HTMLInputElement | null>(null)

// 默认密码提示只在"从未成功登录过本机"时显示（首次部署引导）；
// 一旦成功登录过（LoginPage 写入 snh_has_logged_in 标记），老用户不再看到常驻提示。
const showDefaultHint = ref(false)
onMounted(() => {
  try {
    showDefaultHint.value = !window.localStorage.getItem('snh_has_logged_in')
  } catch {
    showDefaultHint.value = true
  }
})

defineExpose({ focusUser: () => userInputRef.value?.focus() })

function triggerShake(): void {
  errorShake.value = false
  void nextTick(() => {
    errorShake.value = true
    window.setTimeout(() => {
      errorShake.value = false
    }, 500)
  })
}

function onSubmit(): void {
  localError.value = ''
  const u = username.value.trim()
  const p = password.value.trim()
  if (!u) {
    localError.value = '请输入用户名'
    triggerShake()
    return
  }
  if (!p) {
    localError.value = '请输入密码'
    triggerShake()
    return
  }
  emit('submit', { username: u, password: p })
}
</script>

<template>
  <section class="panel" :class="{ 'is-error': errorShake }" role="dialog" aria-label="管理员登录">
    <p v-if="error || localError" class="alert" role="alert">{{ error || localError }}</p>

    <form @submit.prevent="onSubmit" novalidate>
      <div class="field">
        <span class="ic-l" aria-hidden="true">
          <svg viewBox="0 0 24 24">
            <circle cx="12" cy="8" r="4" />
            <path d="M4 21a8 8 0 0 1 16 0" />
          </svg>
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
          <svg viewBox="0 0 24 24">
            <rect x="4" y="11" width="16" height="9" rx="2" />
            <path d="M8 11V8a4 4 0 0 1 8 0v3" />
          </svg>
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
        <svg class="bic" viewBox="0 0 24 24" aria-hidden="true">
          <rect x="4" y="11" width="16" height="9" rx="2" />
          <path d="M8 11V8a4 4 0 0 1 8 0v3" />
        </svg>
        {{ submitting ? '登录中…' : '进入控制台' }} <span class="arr" aria-hidden="true">→</span>
      </button>
    </form>

    <div v-if="helpOpen" class="reset-help" role="note">
      <p class="reset-help__title">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 8v4" />
          <path d="M12 16h.01" />
        </svg>
        忘记密码怎么办
      </p>
      <p>管理员密码无法在线找回，需在<b>服务器端</b>重置：</p>
      <ol>
        <li>查看初始密码文件 <code>.admin_init_password</code>（与凭据同目录）；</li>
        <li>
          或删除凭据文件 <code>emby_notifier_admin.json</code> 后重启服务，系统会重新生成初始密码。
        </li>
      </ol>
      <p class="reset-help__note">登录成功后可在「修改密码」页更新为自定义密码。</p>
    </div>

    <p v-if="showDefaultHint" class="hint">
      默认账号 <b>admin</b> · 默认密码 <b>admin</b>，登录后请立即修改
    </p>
  </section>
</template>
