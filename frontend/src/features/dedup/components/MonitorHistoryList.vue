<script setup lang="ts">
// features/dedup/components/MonitorHistoryList.vue —— 处理记录（不含待确认）
// 每行：时间 · 海报 · 片名与集号 · 版本变化（旧 → 新）· 处理结果与处理人（自动 / 手动）
import { computed } from 'vue'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import type { DedupMediaInfo, MonitorLog } from '../api'
import { formatDateTime, relativeTime } from '../utils'
import { changeText, logDisplay, logTime, logVersions, resultBadge } from '../monitorView'

const props = defineProps<{ logs: MonitorLog[]; media: Record<string, DedupMediaInfo>; loading?: boolean }>()

const TONE_CLASS: Record<string, string> = { ok: 'tone-ok', run: 'tone-run', idle: 'is-idle' }

const rows = computed(() =>
  props.logs.map((l) => {
    const t = logTime(l)
    const badge = resultBadge(l)
    return {
      log: l,
      view: logDisplay(l, props.media),
      when: t == null ? '—' : relativeTime(t),
      at: t == null ? '' : formatDateTime(t),
      change: changeText(logVersions(l)),
      badge,
      tone: TONE_CLASS[badge.tone] ?? '',
    }
  }),
)
</script>

<template>
  <ul class="mon-history m-card" :class="{ 'is-loading': loading }" :aria-busy="loading ? 'true' : undefined">
    <li v-for="r in rows" :key="r.log.log_id" class="mon-hrow" :data-log-id="r.log.log_id">
      <time class="mon-htime" :title="r.at">{{ r.when }}</time>
      <MediaPoster class="mon-hposter" :src="r.view.poster" :kind="r.view.kind" :alt="r.view.title" />
      <div class="mon-htitle" :title="r.log.file_path">
        <b>{{ r.view.title }}</b>
        <small>{{ r.view.episode || (r.view.kind === 'tv' ? '剧集' : '电影') }}</small>
      </div>
      <span class="mon-hchange">{{ r.change }}</span>
      <span class="mon-hresult">
        <span class="mon-hstatus m-status" :class="r.tone">{{ r.badge.text }}</span>
        <small v-if="r.badge.by" class="mon-hby">{{ r.badge.by }}</small>
      </span>
    </li>
  </ul>
</template>

<style scoped>
.mon-history {
  list-style: none;
  margin: 0;
  padding: 6px 0;
  transition: opacity var(--motion) var(--easing);
}
.mon-history.is-loading {
  opacity: 0.55;
}
.mon-hrow {
  display: grid;
  grid-template-columns: 84px 30px minmax(0, 1fr) 220px 128px;
  align-items: center;
  gap: 14px;
  padding: 9px 18px;
  border-top: 1px solid var(--m-line);
}
.mon-hrow:first-child {
  border-top: 0;
}
.mon-htime {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  white-space: nowrap;
}
.mon-hposter {
  width: 30px;
  border-radius: 6px;
}
.mon-hposter :deep(svg) {
  width: 14px;
  height: 14px;
}
.mon-htitle {
  min-width: 0;
}
.mon-htitle b {
  display: block;
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--m-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mon-htitle small {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.mon-hchange {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mon-hresult {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.mon-hstatus.is-idle {
  color: var(--m-text-3);
}
.mon-hstatus.is-idle::before {
  opacity: 0.45;
}
.mon-hby {
  padding: 1px 6px;
  border-radius: 5px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
/* 手机上没有独立的版本变化列，挪到片名下方；处理人标签收起 */
@media (max-width: 768px) {
  .mon-hrow {
    grid-template-columns: 62px 30px minmax(0, 1fr) auto;
    grid-template-areas:
      'time poster title result'
      'time poster change result';
    gap: 2px 10px;
    padding: 9px 12px;
  }
  .mon-htime {
    grid-area: time;
  }
  .mon-hposter {
    grid-area: poster;
  }
  .mon-htitle {
    grid-area: title;
  }
  .mon-hchange {
    grid-area: change;
    font-size: var(--fs-xs);
  }
  .mon-hresult {
    grid-area: result;
  }
  .mon-hby {
    display: none;
  }
}
</style>
