<script setup lang="ts">
// features/auth/components/PwdStrength.vue —— 密码强度指示器
import { computed } from 'vue'

const props = defineProps<{
  password: string
  minLength?: number
}>()

const minLen = computed(() => props.minLength ?? 8)

interface StrengthResult {
  score: number // 0-4
  label: string
  color: string
}

// 计算密码强度
const strength = computed((): StrengthResult => {
  const pwd = props.password
  if (!pwd) return { score: 0, label: '', color: '' }

  let score = 0

  // 长度检查
  if (pwd.length >= minLen.value) score++
  if (pwd.length >= 12) score++

  // 复杂度检查
  if (/[a-z]/.test(pwd) && /[A-Z]/.test(pwd)) score++ // 大小写
  if (/\d/.test(pwd)) score++ // 数字
  if (/[^a-zA-Z0-9]/.test(pwd)) score++ // 特殊字符

  // 限制最大分数为 4
  score = Math.min(score, 4)

  const labels = ['', '弱', '中', '强', '极强']
  const colors = ['', '#ef4444', '#f59e0b', '#eab308', '#22c55e']

  return {
    score,
    label: labels[score],
    color: colors[score],
  }
})

// 验证规则
const rules = computed(() => [
  {
    id: 'length',
    label: `至少 ${minLen.value} 位`,
    valid: props.password.length >= minLen.value,
  },
  {
    id: 'case',
    label: '包含大小写字母',
    valid: /[a-z]/.test(props.password) && /[A-Z]/.test(props.password),
  },
  {
    id: 'number',
    label: '包含数字',
    valid: /\d/.test(props.password),
  },
  {
    id: 'special',
    label: '包含特殊字符',
    valid: /[^a-zA-Z0-9]/.test(props.password),
  },
])
</script>

<template>
  <div v-if="password" class="pwd-strength">
    <!-- 强度条 -->
    <div class="pwd-strength-bar">
      <div
        v-for="i in 4"
        :key="i"
        class="pwd-strength-segment"
        :class="{ active: i <= strength.score }"
        :style="{ '--strength-color': strength.color }"
      ></div>
    </div>

    <!-- 强度标签 -->
    <div v-if="strength.label" class="pwd-strength-label" :style="{ color: strength.color }">
      密码强度：{{ strength.label }}
    </div>

    <!-- 验证规则 -->
    <div class="pwd-rules">
      <div
        v-for="rule in rules"
        :key="rule.id"
        class="pwd-rule"
        :class="{ valid: rule.valid }"
      >
        <svg
          class="pwd-rule-icon"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
        >
          <path v-if="rule.valid" d="M3 8l3 3 7-7" />
          <circle v-else cx="8" cy="8" r="6" opacity="0.3" />
        </svg>
        <span>{{ rule.label }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pwd-strength {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pwd-strength-bar {
  display: flex;
  gap: 6px;
  height: 4px;
}

.pwd-strength-segment {
  flex: 1;
  background: var(--border);
  border-radius: 2px;
  transition: all var(--motion) var(--easing);
}

.pwd-strength-segment.active {
  background: var(--strength-color);
  box-shadow: 0 0 12px var(--strength-color);
}

.pwd-strength-label {
  font-size: 12px;
  font-weight: 500;
  transition: color var(--motion) var(--easing);
}

.pwd-rules {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.pwd-rule {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--text-muted);
  transition: color var(--motion) var(--easing);
}

.pwd-rule.valid {
  color: var(--state-success);
}

.pwd-rule-icon {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  transition: transform var(--motion) var(--easing);
}

.pwd-rule.valid .pwd-rule-icon {
  transform: scale(1.2);
}
</style>
