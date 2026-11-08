<script setup lang="ts">
// features/dedup/components/MonitorPendingCard.vue —— 一条待确认的入库重复
// 一眼看出「新来的是什么版本、库里已有的是什么版本、谁分高」；按钮只改监控记录，不动文件。
import { computed } from 'vue'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import QualityBadges from '@/features/media/components/QualityBadges.vue'
import type { QualityTags } from '@/features/media/quality'
import type { DedupMediaInfo, MonitorLog } from '../api'
import { relativeTime } from '../utils'
import { deltaBadge, formatScore, logDisplay, logTime, logVersions, preferredSide } from '../monitorView'

export type MonitorAction = 'keep_new' | 'keep_old' | 'merge' | 'ignore'

const props = defineProps<{ log: MonitorLog; media: Record<string, DedupMediaInfo>; busy?: boolean; locked?: boolean }>()
const emit = defineEmits<{ action: [action: MonitorAction] }>()

const view = computed(() => logDisplay(props.log, props.media))
const versions = computed(() => logVersions(props.log))
const delta = computed(() => deltaBadge(props.log))
const prefer = computed(() => preferredSide(props.log))
const when = computed(() => {
  const t = logTime(props.log)
  return t == null ? '' : relativeTime(t)
})
const known = (t: QualityTags) => !!(t.res || t.hdr || t.codec || t.source)
const keepClass = (side: 'new' | 'old') => (prefer.value === side ? 'm-btn-primary' : 'm-btn-glass')
</script>

<template>
  <article class="mon-pcard m-card" :class="{ 'is-busy': busy }" :data-log-id="log.log_id">
    <MediaPoster class="mp-poster" :src="view.poster" :kind="view.kind" :alt="view.title" />
    <header class="mp-head">
      <div class="mp-title">
        <h3 :title="log.file_path">{{ view.title }}<span v-if="view.year" class="mp-year">{{ view.year }}</span></h3>
        <p>{{ view.episode || (view.kind === 'tv' ? '剧集' : '电影') }}<span v-if="when" class="mp-when"><i>·</i>{{ when }}入库</span></p>
      </div>
      <span v-if="delta" class="mon-delta" :class="`is-${delta.tone}`">{{ delta.text }}</span>
    </header>

    <div class="mon-ver is-new" :title="log.file_path">
      <span class="mv-label">新入库</span>
      <QualityBadges v-if="known(versions.incoming)" :tags="versions.incoming" />
      <span v-else class="mv-unknown">未识别版本</span>
      <span class="mv-score m-num">{{ formatScore(log.new_score) }}<small>分</small></span>
    </div>
    <div class="mon-ver is-old" :title="log.duplicate_of">
      <span class="mv-label">已有</span>
      <QualityBadges v-if="known(versions.existing)" :tags="versions.existing" />
      <span v-else class="mv-unknown">未识别版本</span>
      <span class="mv-score m-num">{{ formatScore(log.existing_score) }}<small>分</small></span>
    </div>

    <div class="mp-actions">
      <button type="button" class="m-btn m-btn-sm" :class="keepClass('new')" data-action="keep_new" title="之后的重复跟新入库的版本比较" :disabled="locked" @click="emit('action', 'keep_new')">保留新版</button>
      <button type="button" class="m-btn m-btn-sm" :class="keepClass('old')" data-action="keep_old" title="之后的重复继续跟已有版本比较" :disabled="locked" @click="emit('action', 'keep_old')">保留旧版</button>
      <button type="button" class="m-btn m-btn-sm m-btn-glass" data-action="merge" title="记为同一作品的两个版本，不动文件" :disabled="locked" @click="emit('action', 'merge')">合并版本</button>
      <span class="mp-spacer" />
      <span v-if="busy" class="mp-busy" role="status">处理中…</span>
      <button type="button" class="m-btn m-btn-sm m-btn-ghost" data-action="ignore" :disabled="locked" @click="emit('action', 'ignore')">忽略</button>
    </div>
  </article>
</template>

<style scoped>
/* 桌面海报占满左列；手机海报只与标题区并排，版本行和按钮占满整行（窄屏上海报列会挤掉版本标签和按钮） */
.mon-pcard {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  grid-template-areas:
    'poster head'
    'poster new'
    'poster old'
    'poster actions';
  align-content: start;
  column-gap: 16px;
  padding: 16px;
  min-width: 0;
  transition: opacity var(--motion) var(--easing);
}
.mon-pcard.is-busy {
  opacity: 0.7;
}
.mp-poster {
  grid-area: poster;
  width: 72px;
  align-self: start;
}
.mp-head {
  grid-area: head;
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-width: 0;
  margin-bottom: 10px;
}
.mp-title {
  flex: 1;
  min-width: 0;
}
.mp-title h3 {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mp-year {
  margin-left: 8px;
  font-size: 0.86em;
  font-weight: 500;
  color: var(--m-text-3);
}
.mp-title p {
  margin-top: 2px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.mp-title p i {
  margin: 0 6px;
  font-style: normal;
  opacity: 0.5;
}
.mp-when {
  white-space: nowrap;
}
.mon-delta {
  flex-shrink: 0;
  padding: 3px 9px;
  border-radius: 7px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-2);
  background: var(--m-fill-2);
}
.mon-delta.is-up {
  color: var(--state-success);
  background: color-mix(in srgb, var(--state-success) 12%, transparent);
}
.mon-delta.is-down {
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 12%, transparent);
}
.mon-ver {
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  height: 30px;
  padding: 0 10px;
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.mon-ver.is-new {
  grid-area: new;
  color: var(--m-text-2);
  background: var(--m-fill-2);
}
.mon-ver.is-old {
  grid-area: old;
}
.mv-unknown {
  color: var(--m-text-3);
}
.mv-score {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
}
.mon-ver.is-old .mv-score {
  color: var(--m-text-2);
}
.mv-score small {
  margin-left: 1px;
  font-size: var(--fs-xs);
  font-weight: 500;
  color: var(--m-text-3);
}
.mp-actions {
  grid-area: actions;
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 12px;
}
.mp-spacer {
  flex: 1;
}
.mp-busy {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
@media (max-width: 768px) {
  .mon-pcard {
    grid-template-columns: 56px minmax(0, 1fr);
    grid-template-areas:
      'poster head'
      'new new'
      'old old'
      'actions actions';
    column-gap: 12px;
    padding: 12px;
  }
  .mp-poster {
    width: 56px;
    margin-bottom: 12px;
  }
  .mp-head {
    flex-direction: column;
    gap: 6px;
    margin-bottom: 12px;
  }
  .mp-title {
    flex: none;
    align-self: stretch;
  }
  .mp-actions {
    flex-wrap: wrap;
  }
}
</style>
