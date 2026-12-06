import { describe, expect, it } from 'vitest'
import * as sd from '@/features/subscriptions/smartDirs/smartDirs'

const jp: sd.SmartDirEntry = {
  name: '日剧',
  dir: {
    media_types: ['tv'],
    path: '剧集/日本',
    priority: 2,
    conditions: { origin_country: 'JP', release_year: ' 2010-2020 ,!2015' },
    rename_template: 'tv_simple',
    max_file_size_gb: 0,
  },
}
const docs: sd.SmartDirEntry = {
  name: '纪录',
  dir: { media_types: ['movie', 'tv'], path: '/纪录片', priority: 1, title_style: 'with_year' },
}
const templates = { movie: ['movie_simple', 'tv_simple'], tv: ['tv_simple', 'tv_plex'] }

describe('TMDB 智能目录：条件文本', () => {
  it('逗号分开，! 开头的算排除，空项丢掉', () => {
    expect(sd.parseCondition('a, b,, !c ,! d')).toEqual({
      include: ['a', 'b'],
      exclude: ['c', 'd'],
    })
    expect(sd.formatCondition({ include: ['a'], exclude: ['c'] })).toBe('a,!c')
  })
})

describe('TMDB 智能目录：顺序', () => {
  it('表和列表互转保持顺序；显示时优先级小的在前，相同的按原顺序', () => {
    const list = sd.entriesOf({ 日剧: jp.dir, 纪录: docs.dir })
    expect(Object.keys(sd.mapOf(list))).toEqual(['日剧', '纪录'])
    expect(sd.displayOrder(list).map((e) => e.name)).toEqual(['纪录', '日剧'])
    const tie = [jp, { name: '后加', dir: { priority: 2 } }]
    expect(sd.displayOrder(tie).map((e) => e.name)).toEqual(['日剧', '后加'])
  })

  it('新规则默认排最后', () => {
    expect(sd.nextPriority([jp, { name: 'x', dir: { priority: 3.5 } }])).toBe(4)
    expect(sd.nextPriority([])).toBe(1)
  })
})

describe('TMDB 智能目录：草稿', () => {
  it('读出草稿：模板按媒体取，单个 rename_template 是两种媒体共用的后备；0 当不限', () => {
    const d = sd.draftOf(jp)
    expect(d.templates).toEqual({ movie: 'tv_simple', tv: 'tv_simple' })
    expect([d.max_gb, d.title_style, d.media_types]).toEqual([null, 'simple', ['tv']])
    expect(d.conditions[1]).toEqual({
      field: 'release_year',
      include: ['2010-2020'],
      exclude: ['2015'],
    })
  })

  it('什么都没改就原样写回（字段有无、0、原来的条件写法、媒体的先后）', () => {
    const reversed = { name: 'r', dir: { ...docs.dir, media_types: ['tv', 'movie'] } }
    for (const entry of [jp, docs, reversed]) {
      expect(sd.directoryOf(sd.draftOf(entry), entry.dir)).toEqual(entry.dir)
    }
  })

  it('改了哪项只写哪项', () => {
    const moved = sd.directoryOf({ ...sd.draftOf(jp), path: ' 剧集/日韩 ' }, jp.dir)
    expect(moved).toEqual({ ...jp.dir, path: '剧集/日韩' })
    const d = sd.draftOf(jp)
    d.conditions[0] = { field: 'origin_country', include: ['JP', 'KR'], exclude: [] }
    expect(sd.directoryOf(d, jp.dir).conditions).toEqual({
      origin_country: 'JP,KR',
      release_year: ' 2010-2020 ,!2015',
    })
  })

  it('改模板时两种媒体都写进 rename_templates，去掉共用的 rename_template', () => {
    const d = sd.draftOf(jp)
    d.templates.tv = 'tv_plex'
    const out = sd.directoryOf(d, jp.dir)
    expect(out.rename_templates).toEqual({ movie: 'tv_simple', tv: 'tv_plex' })
    expect('rename_template' in out).toBe(false)
  })

  it('清空大小写 null；去掉条件的全部值就删掉这个条件', () => {
    const d = sd.draftOf({
      name: 'a',
      dir: { ...docs.dir, min_file_size_gb: 2, conditions: { title_keyword: 'x' } },
    })
    d.min_gb = null
    d.conditions = [{ field: 'title_keyword', include: [], exclude: [] }]
    const out = sd.directoryOf(d, {
      ...docs.dir,
      min_file_size_gb: 2,
      conditions: { title_keyword: 'x' },
    })
    expect([out.min_file_size_gb, out.conditions]).toEqual([null, {}])
  })

  it('新规则写全字段', () => {
    const d = { ...sd.newDraft([docs]), name: '动漫', path: '动漫' }
    expect(sd.directoryOf(d, null)).toEqual({
      media_types: ['movie', 'tv'],
      path: '动漫',
      priority: 2,
      conditions: {},
      title_style: 'simple',
      rename_templates: { movie: null, tv: null },
      min_file_size_gb: null,
      max_file_size_gb: null,
    })
  })
})

describe('TMDB 智能目录：校验', () => {
  const ctx = { otherNames: ['纪录'], templates }
  const valid = () => ({ ...sd.draftOf(jp), templates: { movie: null, tv: 'tv_plex' } })

  it('合格的草稿没有错误', () => {
    expect(sd.validateDraft(valid(), ctx)).toEqual({})
  })

  it('名称、目录、优先级、媒体、标题格式', () => {
    const errors = sd.validateDraft(
      { ...valid(), name: ' 纪录 ', path: ' ', priority: 0.5, media_types: [], title_style: '' },
      ctx,
    )
    expect(Object.keys(errors).sort()).toEqual([
      'media_types',
      'name',
      'path',
      'priority',
      'title_style',
    ])
    expect(errors.name).toBe('已经有同名的规则')
    expect(sd.validateDraft({ ...valid(), priority: Number.NaN }, ctx).priority).toBeDefined()
  })

  it('选中的媒体用的模板必须还在；没选的媒体不管', () => {
    const gone = { ...valid(), templates: { movie: 'old_custom', tv: 'tv_plex' } }
    expect(sd.validateDraft(gone, ctx)).toEqual({})
    expect(sd.validateDraft({ ...gone, media_types: ['movie', 'tv'] }, ctx).templates).toContain(
      'old_custom',
    )
  })

  it('大小：不小于 0，最小不超过最大', () => {
    expect(sd.validateDraft({ ...valid(), min_gb: 5, max_gb: 2 }, ctx).size).toBe(
      '最小不能大于最大',
    )
    expect(sd.validateDraft({ ...valid(), min_gb: -1 }, ctx).size).toBeDefined()
    expect(sd.validateDraft({ ...valid(), min_gb: 2, max_gb: 2 }, ctx)).toEqual({})
  })

  it('条件：类型是正整数 ID，年份 1800～2200 且从小到大，值不能以 ! 开头', () => {
    const bad = (field: string, include: string[]) =>
      sd.validateDraft({ ...valid(), conditions: [{ field, include, exclude: [] }] }, ctx)
        .conditions
    expect(bad('genre_ids', ['16', '0'])).toBeDefined()
    expect(bad('genre_ids', ['16', '35'])).toBeUndefined()
    expect(bad('release_year', ['2020'])).toBeUndefined()
    expect(bad('release_year', ['2020-2010'])).toBeDefined()
    expect(bad('release_year', ['1700'])).toBeDefined()
    expect(bad('tmdb_keyword', ['0'])).toBeDefined()
    expect(bad('tmdb_keyword', ['210024', 'anime'])).toBeUndefined()
    expect(bad('title_keyword', ['!x'])).toBeDefined()
  })
})

describe('TMDB 智能目录：列表上的说明', () => {
  it('条件：包含和排除分开写，值可以换成字典里的名字', () => {
    const label = (_field: string, value: string) => (value === 'JP' ? '日本' : value)
    expect(sd.conditionSummary(jp.dir, label)).toEqual([
      '起源地区：日本',
      '年份：2010-2020',
      '排除年份：2015',
    ])
  })

  it('大小、命名模板、标题格式', () => {
    expect(sd.sizeText({ min_file_size_gb: 1, max_file_size_gb: 50 })).toBe('1–50 GB')
    expect(sd.sizeText({ min_file_size_gb: 1 })).toBe('1 GB 以上')
    expect(sd.sizeText({ max_file_size_gb: 0 })).toBeNull()
    expect(sd.templateText('tv_plex', 'tv')).toBe('片名 - S01E01')
    expect(sd.templateText(null, 'movie')).toBe('默认：片名 (年份)')
    expect(sd.templateText('my_tpl', 'tv')).toBe('自定义模板 my_tpl')
    expect(sd.titleStyleLabel('with_year')).toBe('片名 (年份)')
    expect(sd.titleStyleLabel('{title} - {year}')).toBe('{title} - {year}')
    // 原型上的名字不当成预设
    expect(sd.templateText('constructor', 'tv')).toBe('自定义模板 constructor')
  })

  it('模板下拉按类别分组，选中的模板用不了也列出来', () => {
    const groups = sd.templateGroups(['tv_plex', 'movie_simple', 'mine'], 'gone')
    expect(groups.map((g) => g.label)).toEqual(['剧集', '电影', '自定义模板', '用不了的模板'])
    expect(groups[0].options).toEqual([{ value: 'tv_plex', label: 'Plex：片名 - S01E01' }])
    expect(sd.templateGroups(['constructor'], null)).toEqual([
      { label: '自定义模板', options: [{ value: 'constructor', label: 'constructor' }] },
    ])
  })

  it('哪些条件用 TMDB 字典', () => {
    expect(sd.dictionariesFor('genre_ids', ['movie', 'tv'])).toEqual(['movie-genres', 'tv-genres'])
    expect(sd.dictionariesFor('origin_country', ['tv'])).toEqual(['countries'])
    expect(sd.dictionariesFor('title_keyword', ['tv'])).toEqual([])
  })
})

describe('TMDB 智能目录：导入文件', () => {
  it('MediaHelp 导出的文件：只留后端认的三项', () => {
    const file = {
      version: '1.0',
      exportTime: 't',
      tmdbDirectoryConfig: { 日剧: jp.dir },
      extra: 1,
    }
    expect(sd.legacyDocument(file)).toEqual({
      document: { version: '1.0', exportTime: 't', tmdbDirectoryConfig: { 日剧: jp.dir } },
      count: 1,
    })
    expect(sd.legacyDocument({ tmdbDirectoryConfig: {} })).toMatchObject({
      document: { version: '1.0', exportTime: '' },
      count: 0,
    })
  })

  it('不是这种文件时说明原因', () => {
    expect(sd.legacyDocument([1])).toEqual({
      error: '文件里没有 TMDB 智能目录（tmdbDirectoryConfig）',
    })
    expect(sd.legacyDocument({ format: 'subnotifyhub_organization', version: 1 })).toEqual({
      error: '这是本程序导出的整理配置，这里只能导入 MediaHelp 的 TMDB 智能目录',
    })
    const many = Object.fromEntries(Array.from({ length: 201 }, (_, i) => [`d${i}`, {}]))
    expect(sd.legacyDocument({ tmdbDirectoryConfig: many })).toEqual({
      error: '一次最多 200 条规则，文件里有 201 条',
    })
    delete many.d0
    expect(sd.legacyDocument({ tmdbDirectoryConfig: many })).toMatchObject({ count: 200 })
  })
})

describe('TMDB 智能目录：没有字典时直接填的值', () => {
  it('按字段认：类型是数字 ID，地区、语言是两个字母的代码，年份去掉空格', () => {
    expect(sd.parseValue('genre_ids', '016')).toEqual({ value: '16' })
    expect(sd.parseValue('genre_ids', '动画')).toHaveProperty('error')
    expect(sd.parseValue('origin_country', 'jp')).toEqual({ value: 'JP' })
    expect(sd.parseValue('production_countries', '日本')).toHaveProperty('error')
    expect(sd.parseValue('original_language', 'JA')).toEqual({ value: 'ja' })
    expect(sd.parseValue('release_year', '2000 - 2010')).toEqual({ value: '2000-2010' })
    expect(sd.parseValue('release_year', '2010-2000')).toHaveProperty('error')
    expect(sd.parseValue('tmdb_keyword', '0')).toHaveProperty('error')
    expect(sd.parseValue('title_keyword', '  剧场版 ')).toEqual({ value: '剧场版' })
  })

  it('! 开头的不收：排除的值填在排除那一栏', () => {
    expect(sd.parseValue('title_keyword', '!预告')).toEqual({
      error: '不用写 !，要排除的填在「排除」里',
    })
  })
})
