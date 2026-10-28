// tests/unit/features/crawler/poster-version-picker.test.ts —— 同番号版本选择（紧贴 CTA 的弹出单选）
// 由旧 poster-rank-panel.test.ts 迁移：radiogroup 语义、选中态、点选发出、缺磁力禁用。

import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'

import PosterVersionPicker from '@/features/crawler/components/PosterVersionPicker.vue'

const CANDIDATES = [
  { article_id: '1', title: '自身', magnet: '', score: undefined, reasons: [] },
  { article_id: '2', title: 'SSIS-001 中文字幕 4K', magnet: 'magnet:?xt=urn:btih:2', score: 86.4, reasons: ['4k', 'subtitle'] },
  { article_id: '3', title: 'SSIS-001 720p', magnet: 'magnet:?xt=urn:btih:3', score: 72, reasons: ['720p'] },
]

const mounted: VueWrapper[] = []
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

function mountPicker(selectedId = '2') {
  const w = mount(PosterVersionPicker, { props: { candidates: CANDIDATES, selectedId }, attachTo: document.body })
  mounted.push(w)
  return w
}

describe('PosterVersionPicker', () => {
  it('按钮概括当前版本（短标签）与版本总数，默认不展开', () => {
    const wrapper = mountPicker()
    const toggle = wrapper.get('[data-test="version-toggle"]')
    expect(toggle.text()).toContain('4K · 中字')
    expect(toggle.text()).toContain('3 个版本')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.find('[data-test="candidate-picker"]').exists()).toBe(false)
  })

  it('展开后是 radiogroup，当前选中项 aria-checked=true', async () => {
    const wrapper = mountPicker()
    await wrapper.get('[data-test="version-toggle"]').trigger('click')
    expect(wrapper.get('[data-test="candidate-picker"]').attributes('role')).toBe('radiogroup')
    const row = wrapper.get('[data-test="candidate-2"]')
    expect(row.attributes('role')).toBe('radio')
    expect(row.attributes('aria-checked')).toBe('true')
    expect(wrapper.get('[data-test="candidate-3"]').attributes('aria-checked')).toBe('false')
  })

  it('点选发出 select 并收起', async () => {
    const wrapper = mountPicker()
    await wrapper.get('[data-test="version-toggle"]').trigger('click')
    await wrapper.get('[data-test="candidate-3"]').trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['3'])
    expect(wrapper.find('[data-test="candidate-picker"]').exists()).toBe(false)
  })

  it('缺磁力的版本禁用', async () => {
    const wrapper = mountPicker()
    await wrapper.get('[data-test="version-toggle"]').trigger('click')
    expect(wrapper.get('[data-test="candidate-1"]').attributes('disabled')).toBeDefined()
  })

  it('显示取整后的评分，没有评分的显示「当前」，并列出评分理由', async () => {
    const wrapper = mountPicker()
    await wrapper.get('[data-test="version-toggle"]').trigger('click')
    expect(wrapper.get('[data-test="candidate-2"]').text()).toContain('86')
    expect(wrapper.get('[data-test="candidate-2"]').text()).toContain('4K 画质 · 中文字幕')
    expect(wrapper.get('[data-test="candidate-1"]').text()).toContain('当前')
  })

  it('展开时 Esc 只收起弹层，不向上冒泡关闭整个详情', async () => {
    const wrapper = mountPicker()
    await wrapper.get('[data-test="version-toggle"]').trigger('click')
    let reachedDocument = false
    const onDoc = () => {
      reachedDocument = true
    }
    // 详情弹层的 useDialogA11y 在 document 捕获阶段监听 Esc；弹层须在更早的 window 捕获阶段拦下。
    document.addEventListener('keydown', onDoc, true)
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    document.removeEventListener('keydown', onDoc, true)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-test="candidate-picker"]').exists()).toBe(false)
    expect(reachedDocument).toBe(false)
  })
})
