<script setup lang="ts">
// features/config/components/panels/TmdbPanel.vue —— TMDB
// 旧版蓝本：static/admin_config/src/pages/tmdb.js render()

import FieldSecret from '../FieldSecret.vue'
import PanelHeader from '../PanelHeader.vue'

const TMDB_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18"/><path d="M9 9v12"/></svg>`
</script>

<template>
  <article class="svc-panel" data-panel="tmdb">
    <PanelHeader
      :icon="TMDB_ICON"
      service="tmdb"
      title="TMDB"
      subtitle="The Movie Database · 影视元数据补全"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">凭证</span>
          <span class="svc-section-meta">从 themoviedb.org → Settings → API 获取 v3 Auth Key</span>
        </div>
        <FieldSecret
          id="settings_tmdb_api_key"
          label="TMDB API Key"
          placeholder="TMDB v3 API Key"
          hint="使用 v3 Auth Key（不是 Bearer Token）"
        />
      </section>
    </div>
  </article>
</template>
