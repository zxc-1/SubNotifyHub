import { describe, it, expect } from 'vitest'
import { createApp } from 'vue'
import { API_KEY, useApi } from '@/composables/useApi'
import { ApiClient } from '@/api/client'

describe('useApi', () => {
  it('throws when ApiClient is not provided', () => {
    const app = createApp({
      setup() {
        useApi()
        return () => null
      },
    })
    expect(() => app.mount(document.createElement('div'))).toThrow(/ApiClient 未注入/)
  })

  it('returns the injected ApiClient instance', () => {
    const client = new ApiClient({ base: '/admin/api' })
    let captured: ApiClient | null = null
    const app = createApp({
      setup() {
        captured = useApi()
        return () => null
      },
    })
    app.provide(API_KEY, client)
    app.mount(document.createElement('div'))
    expect(captured).toBe(client)
  })
})
