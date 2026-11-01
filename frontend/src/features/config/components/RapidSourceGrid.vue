<script setup lang="ts">
// features/config/components/RapidSourceGrid.vue —— 分享来源卡片网格
// 每个来源一张可点击卡片：品牌图标 + 名称 + 状态徽章 + 所需凭据摘要，点击交给父级打开凭据抽屉。
// 首次读取显示骨架卡；刷新时保留已有卡片避免闪烁；读取失败给出重试。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import type { RapidProviderCapability } from '@/features/rapid/types'
import { providerLabel } from '@/features/rapid/utils'
import RapidProviderLogo from './RapidProviderLogo.vue'
import { isAnonymousReadable, sourceBrand, sourceNeeds, sourceStatus } from '../rapidSourceMeta'

const props = defineProps<{
  providers: RapidProviderCapability[]
  loading: boolean
  unreachable: boolean
}>()
const emit = defineEmits<{ select: [providerId: string]; retry: [] }>()

const rows = computed(() =>
  props.providers.map((item) => {
    const name = (item.label || '').trim() || providerLabel(item.provider)
    return {
      id: item.provider_id,
      name,
      status: sourceStatus(item),
      needs: sourceNeeds(item),
      glow: sourceBrand(item.provider_id, name).from,
    }
  }),
)
const showSkeleton = computed(() => props.loading && !props.providers.length)
const anonymousNames = computed(() =>
  rows.value.filter((row) => isAnonymousReadable(row.id)).map((row) => row.name),
)
</script>

<template>
  <div class="rapid-sources" :aria-busy="loading ? 'true' : 'false'">
    <div v-if="unreachable" class="rapid-sources-error" role="alert">
      <Icon name="alert" :size="18" />
      <span class="rapid-sources-error-text">
        <strong>来源状态读取失败</strong>
        <span>请稍后重试，持续失败时请查看服务日志。</span>
      </span>
      <button
        type="button"
        class="btn btn-secondary btn-sm"
        data-action="retry"
        @click="emit('retry')"
      >
        <Icon name="refresh" :size="14" />
        重试
      </button>
    </div>

    <div v-else-if="showSkeleton" class="rapid-sources-grid">
      <span v-for="n in 6" :key="n" class="rapid-source-skeleton" aria-hidden="true" />
    </div>

    <template v-else-if="rows.length">
      <div class="rapid-sources-grid">
        <button
          v-for="row in rows"
          :key="row.id"
          type="button"
          class="rapid-source-card"
          :data-tone="row.status.tone"
          :data-provider="row.id"
          :style="{ '--card-glow': row.glow }"
          :aria-label="`配置 ${row.name} 来源凭据（${row.status.label}）`"
          @click="emit('select', row.id)"
        >
          <RapidProviderLogo
            :provider-id="row.id"
            :label="row.name"
            :size="40"
            :muted="row.status.tone === 'idle'"
          />
          <span class="rapid-source-body">
            <span class="rapid-source-top">
              <span class="rapid-source-name">{{ row.name }}</span>
              <span class="rapid-source-badge">
                <Icon
                  v-if="row.status.tone === 'saved'"
                  name="check"
                  :size="11"
                  :stroke-width="3"
                />
                {{ row.status.label }}
              </span>
            </span>
            <span class="rapid-source-needs" :title="row.needs">
              <span>{{ row.needs }}</span>
            </span>
          </span>
          <Icon class="rapid-source-go" name="chevronRight" :size="16" />
        </button>
      </div>
      <p class="rapid-sources-foot">
        「已配置」表示凭据已加密保存，实际读取能力在浏览分享时验证。<template
          v-if="anonymousNames.length"
          >{{ anonymousNames.join('、') }}无需凭据即可匿名读取分享。</template
        >
      </p>
    </template>

    <p v-else class="rapid-sources-empty">暂无可配置的分享来源。</p>
  </div>
</template>

<style scoped>
.rapid-sources {
  min-width: 0;
}
/* 300px 下限：桌面 workspace 恰好 3 列，九个来源排成 3×3，不留孤卡，副行也不必截断。 */
.rapid-sources-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr));
  gap: 10px;
}

/* ===== 来源卡片 ===== */
.rapid-source-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  width: 100%;
  padding: 14px 12px 14px 14px;
  text-align: left;
  border-radius: 14px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  overflow: hidden;
  cursor: pointer;
  transition:
    transform var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing),
    box-shadow var(--motion) var(--easing),
    background-color var(--motion) var(--easing);
}
/* 品牌色微光：已配置常驻，悬停时所有卡片点亮。 */
.rapid-source-card::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(
    220px 90px at 0% 0%,
    color-mix(in srgb, var(--card-glow) 16%, transparent),
    transparent 70%
  );
  opacity: 0;
  pointer-events: none;
  transition: opacity var(--motion) var(--easing);
}
.rapid-source-card[data-tone='saved']::before,
.rapid-source-card:hover::before {
  opacity: 1;
}
.rapid-source-card[data-tone='saved'] {
  border-color: color-mix(in srgb, var(--card-glow) 30%, var(--border));
}
.rapid-source-card:hover {
  transform: translateY(-2px);
  border-color: color-mix(in srgb, var(--card-glow) 55%, var(--border-strong));
  box-shadow: 0 12px 28px -14px color-mix(in srgb, var(--card-glow) 60%, transparent);
}
.rapid-source-card:active {
  transform: translateY(0);
}
.rapid-source-card:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-source-card:hover .rapid-logo.is-muted {
  filter: none;
  opacity: 1;
}

.rapid-source-body {
  position: relative;
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.rapid-source-top {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.rapid-source-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-strong);
}
.rapid-source-badge {
  flex: 0 0 auto;
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  height: 20px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  white-space: nowrap;
  color: var(--text-faint);
  background: color-mix(in srgb, var(--state-idle) 16%, transparent);
}
.rapid-source-card[data-tone='saved'] .rapid-source-badge {
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.rapid-source-card[data-tone='anonymous'] .rapid-source-badge {
  color: var(--state-info);
  background: color-mix(in srgb, var(--state-info) 14%, transparent);
}
.rapid-source-needs {
  display: block;
  min-width: 0;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.rapid-source-needs > span {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rapid-source-go {
  position: relative;
  flex: 0 0 auto;
  color: var(--text-faint);
  opacity: 0.5;
  transition:
    transform var(--motion-fast) var(--easing),
    opacity var(--motion-fast) var(--easing),
    color var(--motion-fast) var(--easing);
}
.rapid-source-card:hover .rapid-source-go {
  opacity: 1;
  color: var(--text);
  transform: translateX(2px);
}
/* ===== 骨架 / 失败 / 空 ===== */
.rapid-source-skeleton {
  height: 70px;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: linear-gradient(
      100deg,
      transparent 20%,
      color-mix(in srgb, var(--text) 6%, transparent) 50%,
      transparent 80%
    )
    0 0 / 200% 100% var(--surface-2);
  animation: rapid-source-shimmer 1.4s linear infinite;
}
@keyframes rapid-source-shimmer {
  to {
    background-position: -200% 0;
  }
}
.rapid-sources-error {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 14px;
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-error) 34%, transparent);
}
.rapid-sources-error-text {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--fs-sm);
}
.rapid-sources-error-text strong {
  font-size: var(--fs-base);
  font-weight: 600;
}
.rapid-sources-error-text span {
  color: var(--text-faint);
}
.rapid-sources-foot,
.rapid-sources-empty {
  margin-top: 12px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
  text-wrap: pretty;
}
</style>
