// STRM 页的夹具：取值照后端 strm/task_models.py、routes_media_strm.py、routes_media_share_playback.py
import type {
  SharePlaybackCopy,
  StrmArtifactView,
  StrmTaskView,
  StrmUrlParameterView,
} from '@/types/media'

export function makeStrmTask(overrides: Partial<StrmTaskView> = {}): StrmTaskView {
  return {
    task_id: 'strm_task_1',
    name: '115 电影',
    binding_id: 'binding_115',
    base_url: 'http://192.168.1.10:8000',
    enabled: true,
    schedule: { enabled: true, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' },
    path_mappings: [
      { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
    ],
    postprocess: { emby_refresh: true, notify: false },
    task_timeout_seconds: null,
    revision: 3,
    archived: false,
    next_run_at_ms: null,
    last_job_id: null,
    last_state: null,
    ...overrides,
  }
}

export function makeArtifact(overrides: Partial<StrmArtifactView> = {}): StrmArtifactView {
  return {
    artifact_id: 'artifact_1',
    profile_id: 'profile_1',
    binding_id: 'binding_115',
    file_id: 'file_1',
    relative_path: 'Movie (2024)/Movie (2024).strm',
    absolute_path: '/strm/movies/Movie (2024)/Movie (2024).strm',
    content_hash: 'a'.repeat(64),
    state: 'committed',
    revision: 2,
    playback: 'configured',
    committed_at: '2026-12-05T12:00:00Z',
    ...overrides,
  }
}

export function makeReceivedCopy(overrides: Partial<SharePlaybackCopy> = {}): SharePlaybackCopy {
  return {
    copy_id: 'copy_1',
    binding_id: 'binding_115',
    source_id: 'source_1',
    state: 'ready',
    touched_at_ms: Date.UTC(2026, 11, 5, 12, 0),
    file_id: 'file_9',
    name: 'Show.S01E01.mkv',
    size: 2_147_483_648,
    ...overrides,
  }
}

export function makeUrlParams(overrides: Partial<StrmUrlParameterView> = {}): StrmUrlParameterView {
  return {
    revision: 7,
    parameters: {},
    // services/media_workflows/strm/url_parameters.py 的 DEFAULT_PARAMETERS
    defaults: {
      file_id: 'fileId',
      account: 'account',
      share_code: 'shareCode',
      password: 'password',
      file_name: 'fileName',
      share_id: 'shareId',
      target_folder: 'targetFolder',
    },
    ...overrides,
  }
}
