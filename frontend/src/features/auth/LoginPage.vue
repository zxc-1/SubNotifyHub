<script setup lang="ts">
import { ref, onMounted, computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import WarpIntro from './components/WarpIntro.vue'
import SparkAuthShell from './SparkAuthShell.vue'
import AuthForm from './AuthForm.vue'
import { useAuthStore } from '@/stores/auth'
import { useTheme } from '@/composables/useTheme'
import { useAuthApi } from './api'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const auth = useAuthStore()
const authApi = useAuthApi()
const { skin } = useTheme()

// 按皮肤选外壳:经典 = WarpIntro(深色);火花 = SparkAuthShell(浅色)。
// 两者契约一致(variant / tag / @ready / 默认 slot),故用动态组件切换。
const shell = computed(() => (skin.value === 'spark' ? SparkAuthShell : WarpIntro))

const submitting = ref(false)
const errorMsg = ref('')
const formRef = ref<InstanceType<typeof AuthForm> | null>(null)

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
    if (
      active instanceof HTMLElement &&
      active !== document.body &&
      active !== document.documentElement
    )
      return
    formRef.value?.focusUser()
  })
}

async function onSubmit(payload: { username: string; password: string }): Promise<void> {
  if (submitting.value) return
  errorMsg.value = ''
  submitting.value = true
  try {
    const res = await authApi.login(payload)
    // 标记已成功登录过：老用户不再看到「默认账号 admin」常驻提示（仅首次部署可见）
    try {
      localStorage.setItem('snh_has_logged_in', '1')
    } catch {
      /* localStorage 不可用时忽略，提示继续显示无妨 */
    }
    auth.setUser({ name: payload.username })
    auth.setMustChangePassword(res.must_change_password === true)
    toast.success('登录成功')
    if (res.must_change_password) {
      await router.replace({ path: '/password', query: { must: '1' } })
    } else {
      await router.replace(redirectTo.value)
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '登录失败'
    if (msg === 'invalid credentials' || msg === 'UNAUTHORIZED' || msg.includes('401')) {
      errorMsg.value = '用户名或密码错误'
    } else {
      errorMsg.value = msg
    }
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <component :is="shell" variant="login" tag="登录进入媒体订阅控制中心" @ready="onIntroReady">
    <AuthForm ref="formRef" :error="errorMsg" :submitting="submitting" @submit="onSubmit" />
  </component>
</template>
