// 原生卡片拼出来的句子：中文和英文、数字挨着时留一个空格（「用的 115 账号」「Cookie 确认」），
// 标点两边和已经有空格的地方不动。
import { describe, expect, it } from 'vitest'
import { reasonText, spaceCjk } from '@/features/config/components/native/nativeText'

describe('reasonText', () => {
  it('先查原生卡片的说法，再查错误表，都没有就原样显示', () => {
    expect(reasonText('SEARCH_NOT_CONFIGURED')).toBe('还没配置')
    expect(reasonText('INVALID_STATE')).toBe('当前状态下不能这样操作')
    expect(reasonText('SOME_FUTURE_REASON')).toBe('SOME_FUTURE_REASON')
  })

  it('没给原因（null、undefined、空串）回 null，由界面写「原因不明」', () => {
    expect(reasonText(null)).toBeNull()
    expect(reasonText(undefined)).toBeNull()
    expect(reasonText('')).toBeNull()
  })
})

describe('spaceCjk', () => {
  it('中文和英文、数字挨着时补一个空格', () => {
    expect(spaceCjk('原生媒体用的115账号')).toBe('原生媒体用的 115 账号')
    expect(spaceCjk('上面的 115 Cookie确认')).toBe('上面的 115 Cookie 确认')
    expect(spaceCjk('第2季')).toBe('第 2 季')
  })

  it('标点两边、已经有空格的地方不动', () => {
    expect(spaceCjk('原生媒体用的夸克、UC、天翼账号')).toBe('原生媒体用的夸克、UC、天翼账号')
    expect(spaceCjk('订阅、STRM、整理（115）')).toBe('订阅、STRM、整理（115）')
    expect(spaceCjk('还没有 115 账号')).toBe('还没有 115 账号')
    expect(spaceCjk('')).toBe('')
  })
})
