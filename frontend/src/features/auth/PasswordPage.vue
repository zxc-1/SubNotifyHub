<script setup lang="ts">
import { ref, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import GlassIntro from './components/GlassIntro.vue'
import PwdStrength from './components/PwdStrength.vue'
import { useAuthApi } from './api'
import { useAuthStore } from '@/stores/auth'
import './modern.css'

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
          :src="'/static/img/icon.png'"
          alt="SubNotifyHub"
        />
        <h1 class="modern-brand-title">SubNotifyHub</h1>
        <p class="modern-brand-subtitle">Your Media Hub</p>
      </div>
    </div>

    <!-- 右侧：表单区 -->
    <div class="modern-right">
      <div class="modern-form-container" role="dialog" aria-label="修改密码">
        <header class="modern-form-header">
          <h2 class="modern-form-title">{{ mustChange ? '设置新密码' : '修改密码' }}</h2>
          <p class="modern-form-desc">
            {{ mustChange ? '首次登录需要设置新密码' : `当前用户：${userName}` }}
          </p>
        </header>

        <p v-if="errorMsg" class="modern-alert">{{ errorMsg }}</p>

        <form class="modern-form" @submit.prevent="onSubmit">
          <div v-if="!mustChange" class="modern-field">
            <label class="modern-label">当前密码</label>
            <div class="modern-pw-wrap">
              <input
                v-model="currentPw"
                :type="showPw ? 'text' : 'password'"
                class="modern-input"
                autocomplete="current-password"
                placeholder="请输入当前密码"
              />
              <button
                type="button"
                class="modern-pw-eye"
                :aria-label="showPw ? '隐藏密码' : '显示密码'"
                @click="showPw = !showPw"
              >
                <Icon :name="showPw ? 'eye-off' : 'eye'" :size="20" />
              </button>
            </div>
          </div>

          <div class="modern-field">
            <label class="modern-label">新密码</label>
            <div class="modern-pw-wrap">
              <input
                v-model="newPw"
                :type="showPw ? 'text' : 'password'"
                class="modern-input"
                autocomplete="new-password"
                placeholder="至少 8 位"
              />
              <button
                type="button"
                class="modern-pw-eye"
                :aria-label="showPw ? '隐藏密码' : '显示密码'"
                @click="showPw = !showPw"
              >
                <Icon :name="showPw ? 'eye-off' : 'eye'" :size="20" />
              </button>
            </div>
            <PwdStrength :password="newPw" style="margin-top: 12px" />
          </div>

          <div class="modern-field">
            <label class="modern-label">确认新密码</label>
            <input
              v-model="newPw2"
              :type="showPw ? 'text' : 'password'"
              class="modern-input"
              autocomplete="new-password"
              placeholder="再次输入新密码"
              @keydown.enter.prevent="onSubmit"
            />
          </div>

          <button type="submit" class="modern-btn" :disabled="submitting">
            {{ submitting ? '提交中…' : '确认修改' }}
          </button>

          <div v-if="!mustChange" style="text-align: center; margin-top: 16px">
            <RouterLink class="modern-link" to="/login">返回登录</RouterLink>
          </div>
        </form>

        <div class="modern-hint">
          <div>密码要求：至少 8 位，建议包含字母、数字和特殊字符</div>
        </div>
      </div>
    </div>
  </div>
</template>
