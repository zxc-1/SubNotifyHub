import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import {
  ALL_SEASONS,
  parseEpisodeList,
  setEpisodeRange,
  toggleSeason,
  type Selection,
} from '@/features/subscriptions/selection'
import SeasonEpisodePicker from '@/features/subscriptions/components/SeasonEpisodePicker.vue'

const seasons = [
  { season_number: 0, name: '特别篇', episode_count: 9 },
  { season_number: 1, name: '第 1 季', episode_count: 7 },
  { season_number: 2, name: '第 2 季', episode_count: 13 },
]

describe('选集范围的规则（同后端 subscriptions/selection.py）', () => {
  it('一季都不选就是全部季（以后出的新季也算）；选了就是只要这几季，选 S00 就带上特别篇', () => {
    let sel: Selection = ALL_SEASONS
    sel = toggleSeason(sel, 2)
    expect(sel).toEqual({ mode: 'explicit', seasons: [2], include_specials: false })
    sel = toggleSeason(sel, 0)
    expect(sel).toEqual({ mode: 'explicit', seasons: [0, 2], include_specials: true })
    sel = toggleSeason(toggleSeason(sel, 0), 2)
    expect(sel).toEqual({ mode: 'all', seasons: [], include_specials: false })
  })

  it('每季的起止集和排除集；全空就去掉这一季的规则；去掉某季时它的规则一起去掉', () => {
    let sel = toggleSeason(toggleSeason(ALL_SEASONS, 1), 2)
    sel = setEpisodeRange(sel, 2, { min_episode: 3, max_episode: 8, exclude_episodes: [5] })
    expect(sel.episode_ranges).toEqual({
      '2': { min_episode: 3, max_episode: 8, exclude_episodes: [5] },
    })
    expect(
      setEpisodeRange(sel, 2, { min_episode: null, max_episode: null, exclude_episodes: [] }),
    ).toEqual({ mode: 'explicit', seasons: [1, 2], include_specials: false })
    expect(toggleSeason(sel, 2)).toEqual({
      mode: 'explicit',
      seasons: [1],
      include_specials: false,
    })
  })

  it('排除集：逗号、空格分开，支持 5-7 这样的区间；不是正整数的算填错', () => {
    expect(parseEpisodeList('')).toEqual([])
    expect(parseEpisodeList('5, 7 9-10')).toEqual([5, 7, 9, 10])
    expect(parseEpisodeList('3，3、2')).toEqual([2, 3])
    expect(parseEpisodeList('0')).toBe('invalid')
    expect(parseEpisodeList('a')).toBe('invalid')
    expect(parseEpisodeList('9-3')).toBe('invalid')
  })
})

describe('SeasonEpisodePicker', () => {
  it('列出每季和集数；点季切换选中；不选时写明是全部季', async () => {
    const w = mount(SeasonEpisodePicker, { props: { seasons, modelValue: ALL_SEASONS } })
    const chips = w.findAll('[data-season]')
    expect(chips.map((c) => c.text())).toEqual(['特别篇 9 集', '第 1 季 7 集', '第 2 季 13 集'])
    expect(w.find('[data-test="all-seasons"]').text()).toContain('全部季')
    await chips[2].trigger('click')
    expect(w.emitted('update:modelValue')).toEqual([
      [{ mode: 'explicit', seasons: [2], include_specials: false }],
    ])
  })

  it('选中的季可以设最小集、最大集、排除集；最大集小于最小集时提示，不发出去', async () => {
    const value = { mode: 'explicit' as const, seasons: [2], include_specials: false }
    const w = mount(SeasonEpisodePicker, { props: { seasons, modelValue: value } })
    const row = w.find('[data-range="2"]')
    await row.find('input[data-field="min"]').setValue('3')
    expect(w.emitted('update:modelValue')!.at(-1)).toEqual([
      {
        ...value,
        episode_ranges: { '2': { min_episode: 3, max_episode: null, exclude_episodes: [] } },
      },
    ])
    await w.setProps({ modelValue: w.emitted('update:modelValue')!.at(-1)![0] as Selection })
    await row.find('input[data-field="max"]').setValue('2')
    expect(row.find('[role="alert"]').text()).toContain('最大集不能小于最小集')
    expect(w.emitted('update:modelValue')).toHaveLength(1)
    await row.find('input[data-field="exclude"]').setValue('5, 6')
    expect(w.emitted('update:modelValue')).toHaveLength(1)
    await row.find('input[data-field="max"]').setValue('8')
    expect(w.emitted('update:modelValue')!.at(-1)).toEqual([
      {
        ...value,
        episode_ranges: { '2': { min_episode: 3, max_episode: 8, exclude_episodes: [5, 6] } },
      },
    ])
  })

  it('没有季列表（目录没读到）时也能用：说明会订全部季', () => {
    const w = mount(SeasonEpisodePicker, { props: { seasons: [], modelValue: ALL_SEASONS } })
    expect(w.find('[data-season]').exists()).toBe(false)
    expect(w.text()).toContain('全部季')
  })
})
