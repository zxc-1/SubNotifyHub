// 和后端 ipaddress.ip_network(strict=False) 的接受范围对齐：
// 前端标红的项，保存时后端也会拒绝；前端放过的项，后端也接受。
import { describe, expect, it } from 'vitest'
import { cronError, isIntToken, isIpOrCidr } from '@/features/config/validators'

describe('isIpOrCidr', () => {
  it.each([
    '1.2.3.4',
    '10.0.0.0/8',
    '192.168.1.10/24',
    '192.168.0.0/255.255.255.0',
    '::1',
    '2001:db8::/32',
    '::ffff:10.0.0.1',
  ])('accepts %s', (value) => {
    expect(isIpOrCidr(value)).toBe(true)
  })

  it.each([
    '',
    'localhost',
    '1.2.3',
    '256.1.1.1',
    '01.2.3.4',
    '10.0.0.0/33',
    '2001:db8::/129',
    '1.2.3.4/24/8',
    'emby.lan',
  ])('rejects %s', (value) => {
    expect(isIpOrCidr(value)).toBe(false)
  })
})

describe('cronError', () => {
  // 后端 crawler/scheduler/cron.py CronSpec.parse 只接受 5 段。
  it('accepts classic 5-field expressions, including names and steps', () => {
    expect(cronError('5 9 * * *')).toBe('')
    expect(cronError('*/30 8-22 * * MON-FRI')).toBe('')
  })

  it('reports the field count when it is not 5', () => {
    expect(cronError('0 9 * *')).toContain('5 段')
    expect(cronError('0 0 9 * * *')).toContain('6')
  })

  it('treats empty as "use the default", not an error', () => {
    expect(cronError('')).toBe('')
  })
})

describe('isIntToken', () => {
  it('accepts positive and negative integers (chat ids can be negative)', () => {
    expect(isIntToken('12345')).toBe(true)
    expect(isIntToken('-1001234567890')).toBe(true)
  })

  it('rejects usernames and decimals', () => {
    expect(isIntToken('@channel')).toBe(false)
    expect(isIntToken('1.5')).toBe(false)
    expect(isIntToken('')).toBe(false)
  })
})
