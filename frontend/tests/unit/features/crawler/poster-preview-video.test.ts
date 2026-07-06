// tests/unit/features/crawler/poster-preview-video.test.ts — 样片预览视频（P1-A）
// 覆盖：无 src/禁用/危险协议不渲染、合法 src 渲染 <video> 安全属性、
// poster 过滤、volume clamp 写入 element、error 后隐藏+切换 src 重置。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterPreviewVideo from '@/features/crawler/components/PosterPreviewVideo.vue'

const SAFE_SRC = 'https://cdn.example.test/sample.mp4'
const SAFE_POSTER = 'https://cdn.example.test/cover.jpg'

describe('PosterPreviewVideo (P1-A)', () => {
  it('renders nothing without src', () => {
    const wrapper = mount(PosterPreviewVideo, { props: {} })
    expect(wrapper.find('video').exists()).toBe(false)
  })

  it('renders nothing when disabled even with a valid src', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC, enabled: false } })
    expect(wrapper.find('video').exists()).toBe(false)
  })

  it('does not render video for javascript: src', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: 'javascript:alert(1)' } })
    expect(wrapper.find('video').exists()).toBe(false)
  })

  it('does not render video for data: src', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: 'data:video/mp4;base64,AAAA' } })
    expect(wrapper.find('video').exists()).toBe(false)
  })

  it('renders a video for a valid http(s) src', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC } })
    const video = wrapper.get('video')
    expect(video.attributes('src')).toBe(SAFE_SRC)
  })

  it('renders video with safe playback attributes and no autoplay/loop', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC } })
    const video = wrapper.get('video')
    expect(video.attributes('controls')).toBeDefined()
    expect((video.element as HTMLVideoElement).muted).toBe(true)
    expect(video.attributes('preload')).toBe('none')
    expect(video.attributes('referrerpolicy')).toBe('no-referrer')
    expect(video.attributes('autoplay')).toBeUndefined()
    expect(video.attributes('loop')).toBeUndefined()
    expect(video.attributes('crossorigin')).toBeUndefined()
  })

  it('passes a safe poster to the video element', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC, poster: SAFE_POSTER } })
    expect(wrapper.get('video').attributes('poster')).toBe(SAFE_POSTER)
  })

  it('drops an unsafe poster url', () => {
    const wrapper = mount(PosterPreviewVideo, {
      props: { src: SAFE_SRC, poster: 'javascript:alert(1)' },
    })
    expect(wrapper.get('video').attributes('poster')).toBeUndefined()
  })

  it('clamps volume into 0..1 and writes it to the video element', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC, volume: 5 } })
    expect((wrapper.get('video').element as HTMLVideoElement).volume).toBe(1)
  })

  it('applies a fractional volume to the video element', () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC, volume: 0.2 } })
    expect((wrapper.get('video').element as HTMLVideoElement).volume).toBeCloseTo(0.2)
  })

  it('hides the video and shows a hint after an error', async () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC } })
    await wrapper.get('video').trigger('error')
    expect(wrapper.find('video').exists()).toBe(false)
    expect(wrapper.text()).toContain('样片不可用')
  })

  it('re-renders a fresh video after error when src changes', async () => {
    const wrapper = mount(PosterPreviewVideo, { props: { src: SAFE_SRC } })
    await wrapper.get('video').trigger('error')
    expect(wrapper.find('video').exists()).toBe(false)

    await wrapper.setProps({ src: 'https://cdn.example.test/other.mp4' })
    expect(wrapper.find('video').exists()).toBe(true)
    expect(wrapper.get('video').attributes('src')).toBe('https://cdn.example.test/other.mp4')
  })
})
