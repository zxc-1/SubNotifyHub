// 保存失败时后端回 invalid config value: <group>.<field>（services/admin_config/usecases.py save_unified_config），
// 前端换成页面上的叫法：哪个服务、哪个字段。
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import { SERVICE_NAMES, fieldText, invalidFieldOf } from '@/features/config/saveErrors'
import ServiceRail from '@/features/config/components/ServiceRail.vue'

describe('invalidFieldOf', () => {
  it('后端拒绝的字段换成前端字段 id', () => {
    expect(invalidFieldOf('invalid config value: hdhive.checkin_cron')).toBe('hdhive_checkin_cron')
    expect(invalidFieldOf('invalid config value: settings.webhook_allowed_ips')).toBe(
      'settings_webhook_allowed_ips',
    )
    expect(invalidFieldOf('invalid config value: crawler_cd2.base_url')).toBe(
      'crawler_cd2_base_url',
    )
    expect(invalidFieldOf('invalid config value: forward.rex_session_ttl_days')).toBe(
      'forward_rex_session_ttl_days',
    )
  })

  it('不是这类报错、或字段前端不认识时返回 null', () => {
    expect(invalidFieldOf('写入配置失败: update_env_file returned false')).toBeNull()
    expect(invalidFieldOf('unknown config field: hdhive.nope')).toBeNull()
    expect(invalidFieldOf('invalid config value: hdhive.nope')).toBeNull()
    expect(invalidFieldOf('invalid config value: ')).toBeNull()
  })

  it('字段名后面还带原因的报错保留后端原文（换成「值无效」会丢掉原因）', () => {
    // services/admin_config/hdhive_accounts.py merge_hdhive_accounts
    expect(
      invalidFieldOf(
        'invalid config value: hdhive.hdhive_accounts invalid: all submitted accounts are missing username or password',
      ),
    ).toBeNull()
  })
})

describe('fieldText', () => {
  it('写成「服务」里的「字段」', () => {
    expect(fieldText('hdhive', 'Cron 表达式')).toBe('「HDHive」里的「Cron 表达式」')
    expect(fieldText('forward', 'Rex 会话有效期')).toBe(
      '「Forward / Rex 订阅桥」里的「Rex 会话有效期」',
    )
  })

  it('不属于任何服务的字段只写字段名', () => {
    expect(fieldText(null, 'remark')).toBe('「remark」')
  })
})

describe('SERVICE_NAMES', () => {
  it('和左侧服务列表上的名字一致', () => {
    const pinia = createPinia()
    const wrapper = mount(ServiceRail, {
      global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
    const shown = Object.fromEntries(
      wrapper
        .findAll('.service-card')
        .map((card) => [card.attributes('data-service'), card.get('.svc-name').text()]),
    )
    expect(shown).toEqual(SERVICE_NAMES)
    wrapper.unmount()
    useConfigStore(pinia).dispose()
  })
})
