<script setup lang="ts">
// features/config/components/native/NativeRe0SearchCard.vue —— HDHive 面板：原生订阅怎么搜 HDHive（设计 6.6）
// 存在全局配置的 search.re0（和别的原生卡片共用版本号，见 useConfigSection.ts）；
// 上面一行是 GET /search/sources 里 HDHive 现在能不能搜。和面板上面的签到账号是两回事。
import { computed, onMounted, shallowRef } from 'vue'
import { useMediaIntegrationsApi } from '@/api/media/integrations'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import type { SearchSourceStatus } from '@/types/media'
import CfgField from '../CfgField.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldSwitch from '../FieldSwitch.vue'
import NativeCard from './NativeCard.vue'
import { useNativeConfig } from './nativeConfig'
import { ACCESS_MODES, re0SearchSection, re0SourceLine } from './re0View'
import { useConfigSection } from './useConfigSection'

const api = useMediaIntegrationsApi()
const store = useNativeConfig()
const section = useConfigSection(re0SearchSection)
const { draft, saving, message, errors, changed, pending } = section
const source = shallowRef<SearchSourceStatus | undefined>(undefined)

const line = computed(() => re0SourceLine(source.value))

async function loadSource(): Promise<void> {
  try {
    source.value = (await api.searchSources()).items.find((s) => s.id === 're0')
  } catch {
    source.value = undefined
  }
}

async function save(): Promise<void> {
  if (await section.save()) await loadSource()
}

async function resend(): Promise<void> {
  if (await section.resend()) await loadSource()
}

onMounted(() => void loadSource())
</script>

<template>
  <NativeCard
    title="原生订阅搜 HDHive"
    desc="订阅自动找资源时怎么搜 HDHive。和上面签到用的账号不是一回事：签到账号只管签到和 Bot 解锁。"
    :loading="store.loading && !draft"
    :error="draft ? null : store.error"
    @retry="store.load()"
  >
    <p class="native-status" data-role="re0-status" :data-tone="line.tone">
      <span>{{ line.text }}</span>
      <a v-if="line.url" :href="line.url" target="_blank" rel="noopener noreferrer">打开站点</a>
    </p>
    <UnknownOutcome
      v-if="pending"
      :description="pending.description"
      can-resend
      :busy="saving"
      @resend="resend"
      @dismiss="section.dismiss()"
    />
    <p v-if="message" class="native-msg" role="alert">{{ message }}</p>

    <div v-if="draft" class="native-grid">
      <FieldChoice
        id="native-re0-mode"
        v-model="draft.mode"
        label="搜索方式"
        :options="ACCESS_MODES"
        wide
      />
      <CfgField
        label="Bot 用户名"
        label-for="native-re0-bot"
        desc="不填就用 HDHiveBot；「自动」和「Telegram Bot」方式用它。"
      >
        <input
          id="native-re0-bot"
          v-model="draft.bot"
          class="form-input"
          :class="{ 'input-error': !!errors.bot }"
          placeholder="HDHiveBot"
          autocomplete="off"
          spellcheck="false"
          :aria-invalid="errors.bot ? 'true' : undefined"
        />
        <template #below>
          <span v-if="errors.bot" class="form-error">{{ errors.bot }}</span>
        </template>
      </CfgField>
      <FieldSwitch
        id="native-re0-unlock"
        v-model="draft.unlock"
        label="允许用积分解锁"
        desc="只有官方接口能解锁付费资源；订阅每轮最多花下面这么多。"
        plain
      />
      <CfgField label="每轮最多积分" label-for="native-re0-points">
        <input
          id="native-re0-points"
          v-model="draft.points"
          class="form-input"
          :class="{ 'input-error': !!errors.points }"
          inputmode="numeric"
          autocomplete="off"
          :disabled="!draft.unlock"
          :aria-invalid="errors.points ? 'true' : undefined"
        />
        <template #below>
          <span v-if="errors.points" class="form-error">{{ errors.points }}</span>
        </template>
      </CfgField>
      <CfgField label="每轮最多解锁几个" label-for="native-re0-unlocks">
        <input
          id="native-re0-unlocks"
          v-model="draft.unlocks"
          class="form-input"
          :class="{ 'input-error': !!errors.unlocks }"
          inputmode="numeric"
          autocomplete="off"
          :disabled="!draft.unlock"
          :aria-invalid="errors.unlocks ? 'true' : undefined"
        />
        <template #below>
          <span v-if="errors.unlocks" class="form-error">{{ errors.unlocks }}</span>
        </template>
      </CfgField>
    </div>

    <template #foot>
      <span class="native-rev">配置版本 {{ store.revision }}</span>
      <button
        type="button"
        class="btn btn-sm btn-ghost"
        :disabled="!changed || saving"
        @click="section.discard()"
      >
        放弃改动
      </button>
      <button
        type="button"
        class="btn btn-sm btn-primary"
        data-action="save-search"
        :disabled="!changed || saving"
        @click="save"
      >
        {{ saving ? '保存中…' : '保存' }}
      </button>
    </template>
  </NativeCard>
</template>
