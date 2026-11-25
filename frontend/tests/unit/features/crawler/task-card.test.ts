// tests/unit/features/crawler/task-card.test.ts —— 任务卡：状态靠色晕表达、结果行、动作、选择模式
// 状态语义对齐 run_view_service：未启用=off、runStatus=never=pending（等待首次运行，不能误标成暂停）。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import TaskCard from '@/features/crawler/components/tasks/TaskCard.vue'
import type { Task } from '@/features/crawler/api'

function task(over: Partial<Task> = {}): Task {
  return {
    id: 't1',
    name: '每日有码新片',
    enabled: true,
    sources: ['sehuatang', 'x1080x'],
    sections: ['亚洲有码', '中文字幕'],
    keywords: [],
    freq: 'daily',
    lastRun: Date.now() - 3_600_000,
    lastOk: true,
    lastCount: 24,
    healthStatus: 'success',
    runStatus: 'success',
    spark: [12, 18, 9, 22, 15, 19, 24],
    ...over,
  }
}

function mountCard(t: Task = task(), extra: Record<string, unknown> = {}) {
  return mount(TaskCard, { props: { task: t, live: null, selecting: false, selected: false, ...extra } })
}

describe('TaskCard 状态与结果行', () => {
  it('正常：抓到 N 条 + 上次时间 · 频率', () => {
    const w = mountCard()
    expect(w.classes()).toContain('is-ok')
    expect(w.get('[data-test="task-result"]').text()).toContain('抓到 24 条')
    expect(w.text()).toContain('1 小时前')
    expect(w.text()).toContain('每天')
  })

  it('失败 / 运行中 / 暂停 / 等待首次运行', () => {
    const fail = mountCard(task({ healthStatus: 'failed', runStatus: 'failed', lastOk: false }))
    expect(fail.classes()).toContain('is-fail')
    expect(fail.get('[data-test="task-result"]').text()).toContain('上次运行失败')
    const run = mountCard(task({ healthStatus: 'running', runStatus: 'running' }))
    expect(run.classes()).toContain('is-running')
    expect(run.get('[data-test="task-result"]').text()).toContain('运行中')
    const off = mountCard(task({ enabled: false, healthStatus: 'idle' }))
    expect(off.classes()).toContain('is-off')
    expect(off.get('[data-test="task-result"]').text()).toContain('已暂停')
    const pending = mountCard(task({ healthStatus: 'ready', runStatus: 'never', lastRun: undefined }))
    expect(pending.classes()).toContain('is-pending')
    expect(pending.get('[data-test="task-result"]').text()).toContain('等待首次运行')
  })

  it('来源用展示名；板块与关键词；没有关键词时用一枚虚线标签写「不限关键词」', () => {
    const w = mountCard(task({ keywords: ['4K', '原版'] }))
    expect(w.text()).toContain('SHT')
    expect(w.text()).toContain('X1080X')
    expect(w.text()).not.toContain('sehuatang')
    expect(w.text()).toContain('亚洲有码 · 中文字幕')
    expect(w.findAll('.tc-kw').map((k) => k.text())).toEqual(['#4K', '#原版'])
    expect(w.find('[data-test="task-kw-any"]').exists()).toBe(false)
    const plain = mountCard()
    expect(plain.get('[data-test="task-kw-any"]').text()).toBe('不限关键词')
    expect(plain.text()).not.toContain('按来源与板块抓取')
  })

  it('保留 e2e 锚点 .tasks-row，近 7 次走势标注清楚', () => {
    const w = mountCard()
    expect(w.classes()).toContain('tasks-row')
    expect(w.get('.tc-spark').attributes('title')).toBe('近 7 次运行入库量')
  })
})

describe('TaskCard 动作', () => {
  it('点卡片打开编辑；运行 / 编辑按钮各自发事件', async () => {
    const w = mountCard()
    await w.get('[data-test="task-hit"]').trigger('click')
    expect(w.emitted('edit')?.length).toBe(1)
    await w.get('[data-act="run"]').trigger('click')
    expect(w.emitted('run')?.length).toBe(1)
    await w.get('[data-act="edit"]').trigger('click')
    expect(w.emitted('edit')?.length).toBe(2)
  })

  it('启用开关反映 enabled，切换时发出新值', async () => {
    const w = mountCard()
    const sw = w.get('input[data-act="toggle"]')
    expect((sw.element as HTMLInputElement).checked).toBe(true)
    await sw.setValue(false)
    expect(w.emitted('toggle')?.[0]).toEqual([false])
  })

  it('正在跑且匹配 live_run.plan_id 时显示真实进度', () => {
    const live = { plan_id: 't1', plan_name: '每日有码新片', progress_text: '2 / 3', progress_pct: 58 }
    const w = mountCard(task({ healthStatus: 'running', runStatus: 'running' }), { live })
    expect(w.get('[data-test="task-progress"]').attributes('style')).toContain('width: 58%')
    expect(w.text()).toContain('进度 2 / 3')
  })

  it('运行中但没有匹配的 live_run 时进度条走不确定动画', () => {
    const w = mountCard(task({ healthStatus: 'running', runStatus: 'running' }), {
      live: { plan_id: 'other', progress_pct: 10 },
    })
    expect(w.get('[data-test="task-progress"]').classes()).toContain('is-indeterminate')
  })

  it('选择模式：点卡片改为勾选，不再打开编辑，行内动作隐藏', async () => {
    const w = mountCard(task(), { selecting: true, selected: true })
    expect(w.find('[data-test="task-check"]').exists()).toBe(true)
    expect(w.get('[data-test="task-hit"]').attributes('aria-pressed')).toBe('true')
    await w.get('[data-test="task-hit"]').trigger('click')
    expect(w.emitted('select')?.length).toBe(1)
    expect(w.emitted('edit')).toBeUndefined()
    expect(w.find('[data-act="run"]').exists()).toBe(false)
  })
})
