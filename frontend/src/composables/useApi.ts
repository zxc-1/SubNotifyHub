// composables/useApi.ts —— ApiClient 注入与全局实例

import { inject, type InjectionKey } from 'vue'
import { ApiClient } from '@/api/client'

export const API_KEY: InjectionKey<ApiClient> = Symbol('ApiClient')

export function useApi(): ApiClient {
  const api = inject(API_KEY)
  if (!api) throw new Error('ApiClient 未注入：请在 main.ts 中 app.provide(API_KEY, ...)')
  return api
}
