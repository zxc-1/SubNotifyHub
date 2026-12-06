<script setup lang="ts">
// features/strm/components/StrmSettings.vue —— STRM 设置（设计 6.3「设置」）
// 三块各自保存：生成 STRM 的默认值、STRM 链接里的参数名、分享播放和并发。说明写清楚改了以后影响哪些文件。
import { onMounted } from 'vue'
import ErrorCard from '@/components/ErrorCard.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import ByteSize from '@/features/media/components/ByteSize.vue'
import CronField from '@/features/media/components/CronField.vue'
import OptionalNumber from '@/features/media/components/OptionalNumber.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { PLAY_MODE_OPTIONS, URL_PARAMS, strmWarnings } from '../strmSettings'
import { useStrmSettings, type SettingsSection } from '../useStrmSettings'

const store = useStrmSettings()
const {
  loading,
  loadError,
  strm,
  playback,
  params,
  paramsBase,
  timezone,
  state,
  errors,
  changed,
  pending,
} = store
onMounted(() => void store.load())

/** 点过保存才显示本地校验的错；后端报的一直显示，直到下次保存 */
const shown = (section: SettingsSection, key: string): string | undefined =>
  (state[section].submitted ? errors.value[section][key] : undefined) ?? state[section].server[key]
const saveText = (section: SettingsSection) =>
  state[section].saving ? '保存中…' : changed.value[section] ? '保存' : '没有改动'
</script>

<template>
  <section class="sst" aria-labelledby="sst-title">
    <header class="sst-head">
      <h2 id="sst-title" class="sst-title">STRM 设置</h2>
      <p class="sst-lead">
        三块各自保存。播放地址、播放方式这些只是新映射的默认值，已有的任务映射保留自己的。
      </p>
    </header>

    <UnknownOutcome
      v-if="pending"
      :description="pending.intent.description"
      can-resend
      :busy="state[pending.section].saving"
      @resend="store.resend()"
      @dismiss="store.dismiss()"
    />
    <LoadingCard v-if="loading" message="正在读取 STRM 设置…" />
    <div v-else-if="loadError" data-test="load-error">
      <ErrorCard
        title="STRM 设置没读到"
        :message="loadError.message || loadError.title"
        :retry="() => void store.load()"
      />
    </div>
    <template v-else>
      <!-- 生成 STRM 的默认值 -->
      <form class="sst-card m-card" data-section="strm" @submit.prevent="store.save('strm')">
        <h3 class="sst-card-title">生成 STRM 的默认值</h3>
        <label class="sst-field">
          <span class="sst-label">默认播放地址</span>
          <input
            v-model="strm.base_url"
            class="m-input m-num"
            data-field="base_url"
            spellcheck="false"
            inputmode="url"
            placeholder="http://192.168.1.10:8000"
            :aria-invalid="!!shown('strm', 'base_url')"
            :disabled="state.strm.saving"
          />
          <span v-if="shown('strm', 'base_url')" class="sst-error">{{
            shown('strm', 'base_url')
          }}</span>
          <span class="sst-note"
            >STRM 文件里写的地址前缀，播放器要能访问到。任务没填播放地址时用它。</span
          >
          <span
            v-for="w in strmWarnings(strm)"
            :key="w"
            class="sst-note is-warn"
            data-test="strm-warning"
          >
            {{ w }}
          </span>
        </label>
        <fieldset class="sst-field sst-options">
          <legend class="sst-label">播放方式</legend>
          <label v-for="o in PLAY_MODE_OPTIONS" :key="o.value" class="sst-option">
            <input
              v-model="strm.play_mode"
              type="radio"
              name="play_mode"
              :value="o.value"
              :data-play-mode="o.value"
              :disabled="state.strm.saving"
            />
            <span>
              <strong>{{ o.label }}</strong>
              <span class="sst-note">{{ o.hint }}</span>
            </span>
          </label>
        </fieldset>
        <label class="sst-check">
          <input
            v-model="strm.simple_naming"
            type="checkbox"
            data-field="simple_naming"
            :disabled="state.strm.saving"
          />
          <span>
            简洁文件名
            <span class="sst-note">
              开着写成「Movie.strm」；关掉后写成「Movie.账号名.mkv.strm」，同一部片在几个账号都有时不会重名。
            </span>
          </span>
        </label>
        <div class="sst-field sst-short">
          <span class="sst-label">最小文件</span>
          <ByteSize
            v-model="strm.min_file_size_bytes"
            data-field="min_file_size_bytes"
            label="最小文件"
            :disabled="state.strm.saving"
          />
          <span class="sst-note">比这个小的视频不生成 STRM（例如花絮、样片）；空着是不限。</span>
        </div>
        <footer class="sst-foot">
          <p v-if="state.strm.message" class="sst-error" role="alert" data-test="strm-message">
            {{ state.strm.message }}
          </p>
          <button
            type="submit"
            class="m-btn m-btn-primary"
            data-action="save-strm"
            :disabled="state.strm.saving || !changed.strm"
          >
            {{ saveText('strm') }}
          </button>
        </footer>
      </form>

      <!-- STRM 链接里的参数名 -->
      <form
        v-if="params && paramsBase"
        class="sst-card m-card"
        data-section="params"
        @submit.prevent="store.save('params')"
      >
        <h3 class="sst-card-title">STRM 链接里的参数名</h3>
        <p class="sst-note">
          STRM 链接带着文件 ID、账号这些参数，给别的播放器或 MediaHelp
          客户端认。空着用默认的名字；改了以后新生成或修复的 STRM 才用新名字，已经生成的照旧能播。
        </p>
        <div class="sst-params">
          <label v-for="p in URL_PARAMS" :key="p.key" class="sst-param" :data-param="p.key">
            <span class="sst-label">{{ p.label }}</span>
            <input
              v-model="params[p.key]"
              class="m-input m-num"
              spellcheck="false"
              maxlength="64"
              :placeholder="paramsBase.defaults[p.key]"
              :aria-label="`参数名：${p.label}`"
              :aria-invalid="!!shown('params', p.key)"
              :disabled="state.params.saving"
            />
            <span v-if="shown('params', p.key)" class="sst-error">{{
              shown('params', p.key)
            }}</span>
          </label>
        </div>
        <footer class="sst-foot">
          <p v-if="state.params.message" class="sst-error" role="alert" data-test="params-message">
            {{ state.params.message }}
          </p>
          <button
            type="button"
            class="m-btn m-btn-glass"
            data-action="reset-params"
            :disabled="state.params.saving"
            @click="store.resetParams()"
          >
            全部用默认
          </button>
          <button
            type="submit"
            class="m-btn m-btn-primary"
            data-action="save-params"
            :disabled="state.params.saving || !changed.params"
          >
            {{ saveText('params') }}
          </button>
        </footer>
      </form>

      <!-- 分享播放和并发 -->
      <form
        v-if="playback"
        class="sst-card m-card"
        data-section="playback"
        @submit.prevent="store.save('playback')"
      >
        <h3 class="sst-card-title">分享播放和并发</h3>
        <div class="sst-pair">
          <label class="sst-field">
            <span class="sst-label">同时播放上限（路）</span>
            <OptionalNumber
              v-model="playback.max_streams"
              data-field="max_streams"
              :aria-invalid="!!shown('playback', 'max_streams')"
              :disabled="state.playback.saving"
            />
            <span v-if="shown('playback', 'max_streams')" class="sst-error">
              {{ shown('playback', 'max_streams') }}
            </span>
            <span class="sst-note">本机代理的播放同时最多几路，超过的要等。</span>
          </label>
          <label class="sst-field">
            <span class="sst-label">总带宽上限（MiB/s）</span>
            <OptionalNumber
              v-model="playback.bandwidth_mib"
              data-field="bandwidth"
              inputmode="decimal"
              placeholder="不限"
              :aria-invalid="!!shown('playback', 'bandwidth')"
              :disabled="state.playback.saving"
            />
            <span v-if="shown('playback', 'bandwidth')" class="sst-error">
              {{ shown('playback', 'bandwidth') }}
            </span>
            <span class="sst-note">本机代理播放一共最多用多少带宽；空着是不限。</span>
          </label>
        </div>
        <label class="sst-check">
          <input
            v-model="playback.concurrent_copy_enabled"
            type="checkbox"
            data-field="concurrent_copy_enabled"
            :disabled="state.playback.saving"
          />
          <span>
            同时播放时复制
            <span class="sst-note"
              >同一个文件被不同设备同时播放时，先复制一份到网盘再播，避开网盘的同时下载限制。</span
            >
          </span>
        </label>
        <label class="sst-field">
          <span class="sst-label">分享播放的网盘目录</span>
          <input
            v-model="playback.share_target_path"
            class="m-input m-num"
            data-field="share_target_path"
            spellcheck="false"
            placeholder="/分享播放"
            :aria-invalid="!!shown('playback', 'share_target_path')"
            :disabled="state.playback.saving"
          />
          <span v-if="shown('playback', 'share_target_path')" class="sst-error">
            {{ shown('playback', 'share_target_path') }}
          </span>
          <span class="sst-note"
            >播放分享 STRM、同时播放复制时，文件转存到每个账号的这个目录；没有会自动建。</span
          >
        </label>
        <label class="sst-field">
          <span class="sst-label">分享 STRM 的输出目录</span>
          <input
            v-model="playback.share_output_root"
            class="m-input m-num"
            data-field="share_output_root"
            spellcheck="false"
            placeholder="/strm/分享"
            :aria-invalid="!!shown('playback', 'share_output_root')"
            :disabled="state.playback.saving"
          />
          <span v-if="shown('playback', 'share_output_root')" class="sst-error">
            {{ shown('playback', 'share_output_root') }}
          </span>
          <span class="sst-note">
            服务器上的绝对路径，要在 MEDIA_STRM_ALLOWED_ROOTS 允许的目录下；空着时每次生成分享 STRM
            要自己选。
          </span>
        </label>
        <label class="sst-check">
          <input
            v-model="playback.cleanup_enabled"
            type="checkbox"
            data-field="cleanup_enabled"
            :disabled="state.playback.saving"
          />
          定时清理转存的文件
        </label>
        <div v-if="playback.cleanup_enabled" class="sst-field">
          <span class="sst-label">清理时间</span>
          <CronField
            v-model="playback.cleanup_cron"
            label="清理时间"
            :timezone="timezone"
            hide-next
            :disabled="state.playback.saving"
          />
          <span v-if="shown('playback', 'cleanup_cron')" class="sst-error">
            {{ shown('playback', 'cleanup_cron') }}
          </span>
        </div>
        <label class="sst-field sst-short">
          <span class="sst-label">保留天数</span>
          <OptionalNumber
            v-model="playback.copy_retention_days"
            data-field="retention"
            :aria-invalid="!!shown('playback', 'retention')"
            :disabled="state.playback.saving"
          />
          <span v-if="shown('playback', 'retention')" class="sst-error">
            {{ shown('playback', 'retention') }}
          </span>
          <span class="sst-note"
            >转存的文件多少天没播放就清理（定时清理和「立即清理」都按这个）。</span
          >
        </label>
        <footer class="sst-foot">
          <p
            v-if="state.playback.message"
            class="sst-error"
            role="alert"
            data-test="playback-message"
          >
            {{ state.playback.message }}
          </p>
          <button
            type="submit"
            class="m-btn m-btn-primary"
            data-action="save-playback"
            :disabled="state.playback.saving || !changed.playback"
          >
            {{ saveText('playback') }}
          </button>
        </footer>
      </form>
    </template>
  </section>
</template>

<style scoped>
.sst-head {
  margin: 16px 0 14px;
}
.sst-title {
  margin: 0 0 4px;
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--m-text);
}
.sst-lead {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.sst-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin: 0 0 16px;
  padding: 16px 18px;
}
.sst-card-title {
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.sst-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.sst-short {
  max-width: 320px;
}
.sst-label {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sst-note {
  display: block;
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sst-note.is-warn {
  color: var(--state-warning);
}
.sst-error {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
.sst-options {
  gap: 8px;
}
.sst-option,
.sst-check {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.sst-option input,
.sst-check input {
  margin-top: 3px;
  accent-color: var(--accent);
}
.sst-params {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px 14px;
}
.sst-param {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.sst-pair {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px;
}
.sst-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px 10px;
}
.sst-foot .sst-error {
  flex: 1 1 100%;
  text-align: right;
}
@media (max-width: 768px) {
  .sst-pair {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
