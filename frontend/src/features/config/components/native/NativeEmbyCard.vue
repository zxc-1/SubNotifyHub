<script setup lang="ts">
// features/config/components/native/NativeEmbyCard.vue —— Emby 面板里的原生行为设置（设计 6.6「Emby」）
// 地址和 Key 仍在面板上面；这里是原生后端收到 Emby 推送以后怎么办：发哪些通知、剧集合并、
// 删除媒体时同步删 STRM / 云盘文件，以及条目同步（同步删除靠它记下 Emby 条目对应哪个 STRM）。
// 规则和取值见 embyNative.ts，读写见 useEmbyNative.ts。
import { computed, onMounted } from 'vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import CfgField from '../CfgField.vue'
import FieldSwitch from '../FieldSwitch.vue'
import NativeCard from './NativeCard.vue'
import { EMBY_EVENTS, syncSummary } from './embyNative'
import { useEmbyNative } from './useEmbyNative'

const emby = useEmbyNative()
const {
  view,
  draft,
  sync,
  loading,
  loadError,
  busy,
  message,
  pending,
  status,
  errors,
  changed,
  canSave,
  canVerify,
  canSync,
} = emby

const syncLine = computed(() => syncSummary(sync.value, view.value?.server_id ?? null, Date.now()))
const deleteOff = computed(() => !view.value?.delete_strm && !view.value?.delete_cloud)

onMounted(() => void emby.load())
</script>

<template>
  <NativeCard
    title="原生处理 Emby 推送"
    :desc="status?.note ?? ''"
    :badge="status?.badge ?? ''"
    :badge-tone="status?.tone ?? 'idle'"
    :loading="loading && !view"
    :error="view ? null : loadError"
    @retry="emby.load()"
  >
    <template #actions>
      <button
        type="button"
        class="btn btn-sm btn-secondary"
        data-action="verify"
        title="核对集成设置里的地址和 Key 连的还是绑定的那台 Emby"
        :disabled="!canVerify"
        @click="emby.verify()"
      >
        {{ busy === 'verify' ? '核对中…' : '核对服务器' }}
      </button>
    </template>

    <UnknownOutcome
      v-if="pending"
      :description="pending.intent.description"
      can-resend
      :busy="busy !== null"
      @resend="emby.resend()"
      @dismiss="emby.dismiss()"
    />
    <p v-if="message" class="native-msg" role="alert">{{ message }}</p>

    <div v-if="draft" class="native-emby-grid">
      <FieldSwitch
        id="native-emby-enabled"
        v-model="draft.enabled"
        label="由原生后端处理 Emby 推送"
        desc="开着时按下面的设置发通知、同步删除；停用时推送一律忽略。"
        plain
      />
      <FieldSwitch
        id="native-emby-notifications"
        v-model="draft.notifications"
        label="发 Emby 通知"
        desc="只有下面勾选的事件才发。"
        plain
      />
      <fieldset class="native-emby-events" :disabled="!draft.notifications">
        <legend>哪些事件发通知</legend>
        <label v-for="e in EMBY_EVENTS" :key="e.value" class="native-emby-event">
          <input
            v-model="draft.events"
            type="checkbox"
            :value="e.value"
            :data-event="e.value"
            :disabled="!draft.notifications"
          />
          <span>{{ e.label }}</span>
        </label>
      </fieldset>

      <FieldSwitch
        id="native-emby-merge"
        v-model="draft.merge"
        label="合并同一部剧的入库通知"
        desc="同一部剧在等待时间里入库的多集合成一条通知，只合并「新入库」。"
        plain
      />
      <CfgField
        v-if="draft.merge"
        label="合并等待"
        label-for="native-emby-seconds"
        desc="最后一集入库后再等这么久，没有新的就发出（1–3600 秒）。"
      >
        <div class="native-emby-seconds">
          <input
            id="native-emby-seconds"
            v-model="draft.seconds"
            class="form-input"
            :class="{ 'input-error': !!errors.seconds }"
            inputmode="numeric"
            autocomplete="off"
            :aria-invalid="errors.seconds ? 'true' : undefined"
          />
          <span aria-hidden="true">秒</span>
        </div>
        <template #below>
          <span v-if="errors.seconds" class="form-error">{{ errors.seconds }}</span>
        </template>
      </CfgField>

      <FieldSwitch
        id="native-emby-delete_strm"
        v-model="draft.delete_strm"
        label="同步删除 STRM 文件"
        desc="在 Emby 里删除媒体时，删掉本项目生成的对应 STRM。"
        plain
      />
      <FieldSwitch
        id="native-emby-delete_cloud"
        v-model="draft.delete_cloud"
        tone="warn"
        label="同步删除云盘文件"
        desc="连云盘里的源文件一起删，删了找不回来。"
        plain
      />

      <CfgField
        label="通知里的服务器名"
        label-for="native-emby-name"
        desc="通知第一行写「Emby · 名字 · 事件」。"
      >
        <input
          id="native-emby-name"
          v-model="draft.name"
          class="form-input"
          :class="{ 'input-error': !!errors.name }"
          maxlength="200"
          autocomplete="off"
          :aria-invalid="errors.name ? 'true' : undefined"
        />
        <template #below>
          <span v-if="errors.name" class="form-error">{{ errors.name }}</span>
        </template>
      </CfgField>
    </div>

    <div class="native-emby-sync" data-role="sync">
      <div class="native-emby-sync-text">
        <b>条目同步</b>
        <span :data-tone="syncLine.tone">{{ syncLine.text }}</span>
        <small v-if="deleteOff">
          开了同步删除才需要同步条目：后端每 5 分钟读一遍 Emby，记下哪些条目是本项目生成的 STRM。
        </small>
      </div>
      <button
        type="button"
        class="btn btn-sm btn-secondary"
        data-action="sync"
        :disabled="!canSync"
        @click="emby.syncNow()"
      >
        {{ busy === 'sync' ? '同步中…' : '立即同步' }}
      </button>
    </div>

    <template #foot>
      <span class="native-rev" data-role="revision">{{
        view && view.revision > 0 ? `版本 ${view.revision}` : '还没保存过'
      }}</span>
      <button
        type="button"
        class="btn btn-sm btn-ghost"
        data-action="discard"
        :disabled="!changed || busy !== null"
        @click="emby.discard()"
      >
        放弃改动
      </button>
      <button
        type="button"
        class="btn btn-sm btn-primary"
        data-action="save"
        :disabled="!canSave"
        @click="emby.save()"
      >
        {{ busy === 'save' ? '保存中…' : '保存' }}
      </button>
    </template>
  </NativeCard>
</template>

<style scoped>
.native-msg {
  margin: 0;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--state-warning) 40%, var(--border));
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text);
}
.native-emby-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px 22px;
}
.native-emby-events {
  grid-column: 1 / -1;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 12px;
}
.native-emby-events:disabled {
  opacity: 0.55;
}
.native-emby-events legend {
  padding: 0 4px;
  font-size: var(--fs-xs);
  color: var(--muted);
}
.native-emby-event {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--text);
}
.native-emby-seconds {
  display: flex;
  align-items: center;
  gap: 8px;
}
.native-emby-seconds .form-input {
  max-width: 120px;
}
.native-emby-sync {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 14px;
  border-radius: 12px;
  background: var(--surface-1);
  border: 1px solid var(--border);
}
.native-emby-sync-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1 1 260px;
  font-size: var(--fs-sm);
}
.native-emby-sync-text [data-tone='err'] {
  color: var(--state-error);
}
.native-emby-sync-text [data-tone='ok'] {
  color: var(--text);
}
.native-emby-sync-text small {
  color: var(--muted);
  line-height: 1.5;
}
.native-rev {
  margin-right: auto;
  font-size: var(--fs-xs);
  color: var(--muted);
}
.form-error {
  font-size: var(--fs-xs);
  color: var(--state-error);
}
@media (max-width: 720px) {
  .native-emby-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
