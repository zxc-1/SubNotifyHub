// 整理规则的夹具：取值照后端 organization_settings.naming_reference 和 rename_templates.PRESETS
import type { LegacyRulesView, OrganizationReference } from '@/types/media'

export const PRESET_IDS = [
  'tv_plex',
  'tv_simple',
  'tv_detailed',
  'tv_chinese',
  'movie_imdb',
  'movie_detailed',
  'movie_simple',
  'movie_chinese',
  'variety_date',
  'variety_simple',
  'variety_detailed',
  'anime_simple',
  'anime_detailed',
  'doc_simple',
  'doc_detailed',
  'numbered',
  'date_format',
  'group_format',
]

export function makeReference(
  overrides: Partial<OrganizationReference> = {},
): OrganizationReference {
  return {
    condition_fields: [
      'genre_ids',
      'languages',
      'production_countries',
      'origin_countries',
      'release_years',
      'title_keywords',
      'tmdb_keywords',
    ],
    legacy_condition_fields: [
      'genre_ids',
      'original_language',
      'release_year',
      'title_keyword',
      'tmdb_keyword',
      'origin_country',
      'production_countries',
    ],
    title_styles: {
      simple: '{title}',
      with_year: '{title} ({year})',
      with_year_tmdbid: '{title} ({year}) [tmdbid={tmdb_id}]',
    },
    rule_templates: { movie: [...PRESET_IDS], tv: [...PRESET_IDS] },
    template_fields: ['title', 'year', 'season', 'episode', 'tmdb_id', 'extension'],
    integer_template_fields: [
      'day',
      'episode',
      'episode_end',
      'month',
      'season',
      'tmdb_id',
      'year',
    ],
    season_directory_formats: { 'Season 01': 'Season {season:02d}' },
    ...overrides,
  }
}

/** 两条规则：一条剧集的（共用模板 + 条件），一条只给了必填项 */
export function makeLegacyRules(revision = 12): LegacyRulesView {
  return {
    revision,
    tmdbDirectoryConfig: {
      日韩剧: {
        media_types: ['tv'],
        path: '剧集/日韩',
        priority: 1,
        conditions: { origin_country: 'JP,KR', genre_ids: '!16' },
        rename_template: 'tv_plex',
      },
      电影: { media_types: ['movie'], path: '电影', priority: 5 },
    },
  }
}
