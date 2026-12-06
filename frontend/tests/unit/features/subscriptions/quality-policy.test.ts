import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, ref } from 'vue'
import {
  DEFAULT_FACTORS,
  priorityItems,
  qualityTag,
  rankComponents,
  splitExclusions,
  toggleExclusion,
} from '@/features/subscriptions/qualityPolicy'
import QualityPolicy from '@/features/subscriptions/components/QualityPolicy.vue'
import type { SubscriptionQuality } from '@/types/media'

const base: SubscriptionQuality = {
  min_resolution: '1080p',
  excluded_keywords: ['预告', '720P', 'dv'],
  preferred_hdr: [],
  preferred_video_codecs: [],
  legacy_scoring: null,
}

describe('质量标签的口径（同后端 domain/media_workflows/policies.py 的 technical_exclusion）', () => {
  it('分辨率、HDR、编码各自认出来；大小写、空格、点、横线不影响', () => {
    expect(qualityTag('4K')).toEqual(['resolution', 2160])
    expect(qualityTag('1080P')).toEqual(['resolution', 1080])
    expect(qualityTag('Dolby Vision')).toEqual(['hdr', 'dolby_vision'])
    expect(qualityTag('dv')).toEqual(['hdr', 'dolby_vision'])
    expect(qualityTag('HDR10+')).toEqual(['hdr', 'hdr10_plus'])
    expect(qualityTag('H.265')).toEqual(['video_codec', 'hevc'])
    expect(qualityTag('x264')).toEqual(['video_codec', 'avc'])
    expect(qualityTag('预告')).toBeNull()
  })

  it('排除项分成技术标签和普通关键词；点标签时同一个标签的别名一起去掉', () => {
    expect(splitExclusions(base.excluded_keywords)).toEqual({
      labels: ['720p', 'Dolby Vision'],
      keywords: ['预告'],
    })
    expect(toggleExclusion(base.excluded_keywords, '720p')).toEqual(['预告', 'dv'])
    expect(toggleExclusion(base.excluded_keywords, 'AVC')).toEqual(['预告', '720P', 'dv', 'AVC'])
    // 后端没给排除项时当空表
    expect(splitExclusions(undefined)).toEqual({ labels: [], keywords: [] })
    expect(toggleExclusion(undefined, '720p')).toEqual(['720p'])
  })

  it('优先顺序：已有的按原顺序换成规范写法、去重并打开；没列到的关着补在后面（没列到的后端只给低分，不能悄悄补进顺序）', () => {
    const on = (items: Array<{ label: string; enabled: boolean }>) =>
      items.map((i) => `${i.label}${i.enabled ? '' : '（关）'}`)
    expect(on(priorityItems(['4K', 'dv'], 'resolution'))).toEqual([
      '2160p',
      '1080p（关）',
      '720p（关）',
      '480p（关）',
    ])
    expect(on(priorityItems(['720p', '2160p'], 'resolution'))).toEqual([
      '720p',
      '2160p',
      '1080p（关）',
      '480p（关）',
    ])
    // 还没开评分：按默认顺序全开
    expect(on(priorityItems(undefined, 'hdr'))).toEqual([
      'Dolby Vision',
      'HDR10+',
      'HDR Vivid',
      'HDR10',
      'HDR',
    ])
    expect(on(priorityItems(['avc'], 'video_codec'))).toEqual([
      'AVC',
      'HEVC（关）',
      'AV1（关）',
      'VP9（关）',
    ])
  })

  it('评分分量写中文，按后端给的键读，没给的不显示', () => {
    expect(
      rankComponents({
        resolution: 2160,
        hdr: 2,
        video_codec: 0,
        legacy_score: 61.5,
        audio_codec: null,
      }),
    ).toEqual([
      { key: 'resolution', label: '分辨率', value: '2160p' },
      { key: 'hdr', label: 'HDR 偏好', value: '2' },
      { key: 'video_codec', label: '编码偏好', value: '0' },
      { key: 'legacy_score', label: '综合分', value: '61.5' },
    ])
  })
})

describe('QualityPolicy', () => {
  it('最低分辨率可以选不限；选了就写进去', async () => {
    const w = mount(QualityPolicy, { props: { modelValue: base } })
    const select = w.find<HTMLSelectElement>('select[data-field="min_resolution"]')
    expect(select.element.value).toBe('1080p')
    await select.setValue('')
    expect(w.emitted('update:modelValue')![0][0]).toMatchObject({ min_resolution: null })
  })

  it('排除标签：点一下加上、再点去掉；普通关键词单独一栏', async () => {
    const w = mount(QualityPolicy, { props: { modelValue: base } })
    expect(w.find('[data-exclude="720p"]').attributes('aria-pressed')).toBe('true')
    await w.find('[data-exclude="720p"]').trigger('click')
    expect(
      (w.emitted('update:modelValue')![0][0] as SubscriptionQuality).excluded_keywords,
    ).toEqual(['预告', 'dv'])
    const keywords = w.find<HTMLInputElement>('input[data-field="keywords"]')
    expect(keywords.element.value).toBe('预告')
    await keywords.setValue('预告, 花絮')
    expect(
      (w.emitted('update:modelValue')!.at(-1)![0] as SubscriptionQuality).excluded_keywords,
    ).toEqual(['720P', 'dv', '预告', '花絮'])
  })

  it('关键词一栏能接着打逗号（按 v-model 重新渲染时不吞字）', async () => {
    const quality = ref<SubscriptionQuality>({ ...base, excluded_keywords: ['720P'] })
    const Host = defineComponent({
      setup: () => () =>
        h(QualityPolicy, {
          modelValue: quality.value,
          'onUpdate:modelValue': (next: SubscriptionQuality) => (quality.value = next),
        }),
    })
    const input = mount(Host).find<HTMLInputElement>('input[data-field="keywords"]')
    await input.setValue('预告,')
    expect(input.element.value).toBe('预告,')
    await input.setValue('预告, 花絮')
    expect(quality.value.excluded_keywords).toEqual(['720P', '预告', '花絮'])
  })

  it('没开评分时按默认顺序显示；调了顺序就把三张顺序表和六个开关都写上（开关全开）', async () => {
    const w = mount(QualityPolicy, { props: { modelValue: base } })
    expect(w.find('[data-test="scoring-default"]').exists()).toBe(true)
    await w.find('[data-order="resolution"] [data-move="down"]').trigger('click')
    const next = w.emitted('update:modelValue')![0][0] as SubscriptionQuality
    expect(next.legacy_scoring).toEqual({
      resolution_priority: ['1080p', '2160p', '720p', '480p'],
      hdr_priority: ['Dolby Vision', 'HDR10+', 'HDR Vivid', 'HDR10', 'HDR'],
      codec_priority: ['HEVC', 'AVC', 'AV1', 'VP9'],
      scoring_factors: DEFAULT_FACTORS,
    })
  })

  it('评分开关：关掉一项，六个都显式写上（后端给了字典就只认写成 true 的）', async () => {
    const scored = {
      ...base,
      legacy_scoring: {
        resolution_priority: ['2160p'],
        hdr_priority: [],
        codec_priority: [],
        scoring_factors: {},
      },
    }
    const w = mount(QualityPolicy, { props: { modelValue: scored } })
    await w.find('input[data-factor="file_size"]').setValue(false)
    const next = w.emitted('update:modelValue')![0][0] as SubscriptionQuality
    expect(next.legacy_scoring?.scoring_factors).toEqual({
      resolution: true,
      hdr: true,
      codec: true,
      source: true,
      audio: true,
      file_size: false,
    })
    // 只改了开关，顺序照原样存，不把没列到的补进去
    expect(next.legacy_scoring?.resolution_priority).toEqual(['2160p'])
    expect(next.legacy_scoring?.hdr_priority).toEqual([])
  })
})
