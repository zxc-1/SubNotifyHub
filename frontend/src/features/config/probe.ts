// features/config/probe.ts —— 测试结果和首页后台检查的展示数据
// 面板头部的状态胶囊和概览链路里的「连接」节点读同一份数据，避免两处说法不一致。

import { computed, onMounted, type ComputedRef } from 'vue'
import { storeToRefs } from 'pinia'
import { useConfigStore } from './store'
import { relativeTime } from './utils'
import { useServiceHealth, type HealthServiceId } from './health'
import type { ServiceId, ServiceStatus } from './api'

export type Tone = 'ok' | 'warn' | 'err' | 'idle'

export interface ProbeView {
  status: ServiceStatus
  // 上次测试的耗时（毫秒，已取整）；没测过或失败时为 null
  latency: number | null
  // 「3 分钟前测试」；没测过时为空
  when: string
  // 失败或警告的原因
  message: string
  // 表单改过、上次结果已经不代表当前配置
  edited: boolean
}

export function useProbe(service: ServiceId): ComputedRef<ProbeView> {
  const { services } = storeToRefs(useConfigStore())
  return computed(() => {
    const s = services.value[service]
    const status = (s?.status ?? 'idle') as ServiceStatus
    const ms = s?.latency_ms
    const latency =
      status === 'ok' && Number.isFinite(ms) ? Math.max(1, Math.round(ms as number)) : null
    const tested = status === 'ok' || status === 'warn' || status === 'err'
    return {
      status,
      latency,
      when: tested && s?.ts ? `${relativeTime(s.ts)}测试` : '',
      message: status === 'err' || status === 'warn' ? String(s?.message ?? '') : '',
      edited: s?.source === 'edit',
    }
  })
}

export interface BackgroundView {
  text: string
  tone: Tone
}

// 首页健康检查用已保存的配置，每 60 秒一次；和手动测试分开显示。
// 后端 _to_ui：online 的 detail 是「OK 23ms」，warning 是「待检测/待授权」，offline 是错误原因。
export function useBackgroundCheck(id: HealthServiceId): ComputedRef<BackgroundView> {
  const health = useServiceHealth()
  onMounted(() => void health.ensure())
  return computed(() => {
    if (health.state.failed) return { text: '后台检查暂不可用', tone: 'idle' }
    const entry = health.state.services[id]
    if (!entry)
      return { text: health.state.loading ? '后台检查读取中…' : '暂无后台检查', tone: 'idle' }
    if (entry.configured === false) return { text: '后台检查：未配置', tone: 'idle' }
    const parsed = entry.checked_at ? Date.parse(entry.checked_at) : NaN
    const checked = Number.isFinite(parsed) ? relativeTime(parsed) : ''
    if (entry.status === 'online') {
      const latency = entry.latency_ms ? `${Math.round(entry.latency_ms)}ms` : ''
      return { text: ['后台检查在线', latency, checked].filter(Boolean).join(' · '), tone: 'ok' }
    }
    if (entry.status === 'warning') {
      return {
        text: ['后台检查', entry.detail || '待检测', checked].filter(Boolean).join(' · '),
        tone: 'warn',
      }
    }
    return {
      text: ['后台检查离线', entry.detail, checked].filter(Boolean).join(' · '),
      tone: 'err',
    }
  })
}

// 秒数的人话写法：60 秒以上换成分钟，3600 秒以上换成小时；整除时不带小数。
export function formatSeconds(sec: number): string {
  if (!Number.isFinite(sec)) return '—'
  const fmt = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1).replace(/\.0$/, ''))
  if (Math.abs(sec) >= 86400 && sec % 3600 === 0) return `${fmt(sec / 86400)} 天`
  if (Math.abs(sec) >= 3600 && sec % 60 === 0) return `${fmt(sec / 3600)} 小时`
  if (Math.abs(sec) >= 60 && sec % 60 === 0) return `${fmt(sec / 60)} 分钟`
  return `${fmt(sec)} 秒`
}
