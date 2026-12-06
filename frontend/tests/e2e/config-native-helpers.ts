import type { Page } from '@playwright/test'
import type { Re0Account } from '../../src/types/media'
import {
  makeEmbyServer,
  makeNotificationStatus,
  makeRe0Account,
  makeRecyclePassword,
} from '../fixtures/media/integrations'
import { makeCloudAccount } from '../fixtures/media/subscriptions'
import { mockNativeMedia, type NativeMediaMock } from './media-helpers'

// 配置页面板里原生卡片（P2b）读的接口：Emby 原生设置、网盘账号、回收站密码、通知状态、
// 搜索来源和 HDHive 授权状态。在 mockNativeMedia 之上加一层（后注册的路由优先），别的照旧交给它。

export const RE0_SOURCE = {
  id: 're0',
  in_plan: true,
  enabled: true,
  order: 1,
  available: true,
  reason: null,
  resource_kinds: ['share', 'magnet'],
  access_mode: 'web',
  user_entry_url: 'https://re0.me/search?keyword=',
  supports_keywords: true,
  supports_tmdb_id: false,
  supports_pagination: false,
  credentials_required: false,
  unlock_ready: false,
  actions: ['open_website'],
}

export async function mockConfigNative(
  page: Page,
  init: { re0Account?: Re0Account } = {},
): Promise<NativeMediaMock> {
  const media = await mockNativeMedia(page)
  const reads: Record<string, unknown> = {
    '/emby/server': makeEmbyServer(),
    '/cloud-accounts': [
      makeCloudAccount(),
      makeCloudAccount({
        binding_id: 'bquark',
        provider_id: 'quark',
        name: '夸克主号',
        is_default: false,
      }),
    ],
    '/maintenance/recycle-passwords/binding_115': makeRecyclePassword(),
    '/config-tools/notifications/status': makeNotificationStatus(),
    '/search/sources': { items: [RE0_SOURCE], next_cursor: null, total: 1 },
    '/search/re0/account':
      init.re0Account ?? makeRe0Account({ state: 'error', reason: 'SEARCH_PROTOCOL_UNVERIFIED' }),
  }
  await page.route('**/api/media/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace(/^\/api\/media/, '')
    if (request.method() !== 'GET' || !(path in reads)) return route.fallback()
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true, data: reads[path] }),
    })
  })
  return media
}
