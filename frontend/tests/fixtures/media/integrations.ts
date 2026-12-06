// tests/fixtures/media/integrations.ts —— 集成总线原生卡片（P2b）的测试夹具
// 取值照后端：application/usecases/media_workflows/emby_servers.py（DEFAULT_POLICY）、
// services/media_workflows/search/re0_account.py（_Account 的默认值）、
// integrations/hdhive/openapi.py（authorization_url 的格式，state 在查询串里）、
// application/usecases/media_workflows/config_tools.py（notification_status）。
import type {
  CloudAccountUsageView,
  EmbyItemSyncView,
  EmbyServerView,
  NotificationStatus,
  RecyclePasswordView,
  Re0Account,
  Re0Authorization,
} from '../../../src/types/media'

/** 保存过的 Emby 设置（绑定到一台服务器） */
export function makeEmbyServer(overrides: Partial<EmbyServerView> = {}): EmbyServerView {
  return {
    server_id: 'f3a9c1e2d4b54c0d8e7f6a5b4c3d2e1f',
    revision: 3,
    name: 'Emby',
    url: 'http://127.0.0.1:8096',
    configured: true,
    enabled: true,
    notifications: true,
    events: ['library.new', 'playback.start', 'playback.stop', 'playback.pause'],
    aggregate_seconds: 15,
    delete_strm: false,
    delete_cloud: false,
    proxy_port: null,
    proxy_running: false,
    restart_required: false,
    ...overrides,
  }
}

/** 没保存过：server_id 是 null、revision 是 0、enabled 是 false，其余是默认值 */
export function makeUnsavedEmbyServer(overrides: Partial<EmbyServerView> = {}): EmbyServerView {
  return makeEmbyServer({ server_id: null, revision: 0, enabled: false, ...overrides })
}

export function makeEmbySync(overrides: Partial<EmbyItemSyncView> = {}): EmbyItemSyncView {
  return {
    server_id: 'f3a9c1e2d4b54c0d8e7f6a5b4c3d2e1f',
    scanned: 1280,
    observed: 42,
    ...overrides,
  }
}

export function makeAccountUsage(
  items: CloudAccountUsageView['items'] = [],
): CloudAccountUsageView {
  return { items }
}

export function makeRecyclePassword(
  overrides: Partial<RecyclePasswordView> = {},
): RecyclePasswordView {
  return { binding_id: 'binding_115', configured: false, revision: 0, ...overrides }
}

export function makeNotificationStatus(
  state: NotificationStatus['telegram']['state'] = 'ready',
): NotificationStatus {
  return {
    telegram: {
      enabled: state !== 'disabled',
      configured: state === 'ready' || state === 'dry_run',
      state,
    },
  }
}

/** HDHive OAuth 账号：没配应用时是 unconfigured / SEARCH_AUTH_REQUIRED */
export function makeRe0Account(overrides: Partial<Re0Account> = {}): Re0Account {
  return {
    state: 'unconfigured',
    account_revision: 1,
    account_generation: 0,
    masked_identity: null,
    scopes: [],
    expires_at: null,
    reason: 'SEARCH_AUTH_REQUIRED',
    ...overrides,
  }
}

export function makeRe0Authorization(overrides: Partial<Re0Authorization> = {}): Re0Authorization {
  return {
    challenge_id: 're0ch_0f1e2d3c4b5a',
    challenge_revision: 1,
    authorization_url:
      'https://re0.me/openapi/authorize?client_id=snh-app&redirect_uri=https%3A%2F%2Fexample.test%2Fcallback&scope=query+unlock+vip+meta&state=st-123',
    expires_at: '2026-12-06T10:10:00Z',
    ...overrides,
  }
}
