<script setup lang="ts">
// features/subscriptions/components/SubscriptionForm.vue —— 订阅的「存哪、怎么找」（新建第 3 步、编辑）
// 名称、存到哪（账号 + 目录）、STRM（开关 + 配置）、定时、追更和整理，下面是策略各分组（PolicyGroups）。
// 换账号时 STRM 配置换成那个账号能用的第一个；要生成 STRM 又没选配置时也自动选上第一个。
import { computed, watch } from 'vue'
import CloudDirPicker from '@/features/media/components/CloudDirPicker.vue'
import CronField from '@/features/media/components/CronField.vue'
import type { CloudAccountView, StrmProfileView, SubscriptionPolicy } from '@/types/media'
import {
  usableProfiles,
  type DraftErrors,
  type FormDraft,
  type SourceOption,
} from '../subscriptionForm'
import PolicyGroups from './PolicyGroups.vue'

const props = withDefaults(
  defineProps<{
    modelValue: FormDraft
    mediaType: 'movie' | 'tv'
    /** 作品原名，名称留空时用它 */
    title: string
    defaults: SubscriptionPolicy
    sources: SourceOption[]
    accounts: CloudAccountView[]
    profiles: StrmProfileView[]
    extensions: string[]
    errors?: DraftErrors
    nextRunAt?: string | null
    disabled?: boolean
  }>(),
  { errors: () => ({}), nextRunAt: null, disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [draft: FormDraft] }>()

const d = computed(() => props.modelValue)
const profileOptions = computed(() =>
  d.value.target ? usableProfiles(props.profiles, d.value.target.binding_id) : [],
)

function update(patch: Partial<FormDraft>): void {
  emit('update:modelValue', { ...props.modelValue, ...patch })
}

function checked(event: Event): boolean {
  return (event.target as HTMLInputElement).checked
}

// 账号换了、配置列表读到了：当前选的配置不能用就换成第一个能用的
watch(
  () => [d.value.generate_strm, profileOptions.value.map((p) => p.profile_id).join(',')] as const,
  () => {
    if (!d.value.generate_strm) return
    const ids = profileOptions.value.map((p) => p.profile_id)
    const current = d.value.strm_profile_id
    if (current !== null && ids.includes(current)) return
    const next = ids[0] ?? null
    if (next !== current) update({ strm_profile_id: next })
  },
  { immediate: true },
)

const ORGANIZE = [
  { value: 'rules', label: '按 TMDB 智能目录规则' },
  { value: 'yes', label: '整理到规则目录' },
  { value: 'no', label: '不整理' },
] as const

const organizeValue = computed(() =>
  d.value.organize === null ? 'rules' : d.value.organize ? 'yes' : 'no',
)

function onOrganize(event: Event): void {
  const value = (event.target as HTMLSelectElement).value
  update({ organize: value === 'rules' ? null : value === 'yes' })
}
</script>

<template>
  <div class="sf">
    <section class="sf-section" data-section="name" :class="{ 'is-invalid': errors.name }">
      <label class="sf-field">
        <span class="sf-label">显示名称</span>
        <input
          class="m-input"
          data-field="display_name"
          :value="d.display_name"
          :placeholder="title"
          :disabled="disabled"
          maxlength="256"
          @input="update({ display_name: ($event.target as HTMLInputElement).value })"
        />
      </label>
      <p class="sf-hint">留空就用作品原名。</p>
    </section>

    <section class="sf-section" data-section="target" :class="{ 'is-invalid': errors.target }">
      <span class="sf-label">存到哪</span>
      <CloudDirPicker
        :accounts="accounts"
        :model-value="d.target"
        :disabled="disabled"
        @update:model-value="update({ target: $event })"
      />
      <p v-if="errors.target" class="sf-error" role="alert">{{ errors.target }}</p>
    </section>

    <section class="sf-section" data-section="strm" :class="{ 'is-invalid': errors.strm }">
      <div class="sf-line">
        <label class="sf-switch">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            data-field="generate_strm"
            :checked="d.generate_strm"
            :disabled="disabled"
            @change="update({ generate_strm: checked($event) })"
          />
          生成 STRM
        </label>
        <select
          v-if="d.generate_strm"
          class="m-select"
          data-field="strm_profile_id"
          aria-label="STRM 配置"
          :value="d.strm_profile_id ?? ''"
          :disabled="disabled || profileOptions.length === 0"
          @change="update({ strm_profile_id: ($event.target as HTMLSelectElement).value || null })"
        >
          <option value="" disabled>选择 STRM 配置</option>
          <option v-for="p in profileOptions" :key="p.profile_id" :value="p.profile_id">
            {{ p.name }}
          </option>
        </select>
      </div>
      <p class="sf-hint">保存到网盘以后在 Emby 媒体库里生成 STRM，配置在 STRM 页面里管。</p>
      <p v-if="errors.strm" class="sf-error" role="alert">{{ errors.strm }}</p>
    </section>

    <section class="sf-section" data-section="schedule" :class="{ 'is-invalid': errors.schedule }">
      <label class="sf-switch">
        <input
          type="checkbox"
          role="switch"
          class="m-switch"
          data-field="schedule_enabled"
          :checked="d.schedule.enabled"
          :disabled="disabled"
          @change="update({ schedule: { ...d.schedule, enabled: checked($event) } })"
        />
        定时运行
      </label>
      <CronField
        v-if="d.schedule.enabled"
        :model-value="d.schedule.cron"
        :timezone="d.schedule.timezone"
        :next-run-at="nextRunAt"
        :disabled="disabled"
        @update:model-value="update({ schedule: { ...d.schedule, cron: $event } })"
      />
      <p v-else class="sf-hint">不定时运行：只在手动「立即运行」或「运行全部」时跑。</p>
      <p v-if="errors.schedule" class="sf-error" role="alert">{{ errors.schedule }}</p>
    </section>

    <section class="sf-section" data-section="follow" :class="{ 'is-invalid': errors.follow }">
      <label v-if="mediaType === 'tv'" class="sf-switch">
        <input
          type="checkbox"
          role="switch"
          class="m-switch"
          data-field="continue_ongoing"
          :checked="d.continue_ongoing"
          :disabled="disabled"
          @change="update({ continue_ongoing: checked($event) })"
        />
        连载中继续追新集
      </label>
      <label class="sf-switch">
        <input
          type="checkbox"
          role="switch"
          class="m-switch"
          data-field="pause_when_complete"
          :checked="d.pause_when_complete"
          :disabled="disabled"
          @change="update({ pause_when_complete: checked($event) })"
        />
        追齐后自动暂停
      </label>
      <label class="sf-field">
        <span class="sf-label">整理</span>
        <select
          class="m-select"
          data-field="organize"
          :value="organizeValue"
          :disabled="disabled"
          @change="onOrganize"
        >
          <option v-for="o in ORGANIZE" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>
      </label>
      <p v-if="organizeValue !== 'no'" class="sf-hint" data-test="organize-hint">
        TMDB 智能目录规则里的相对路径放在上面选的目录下，以 / 开头的从网盘根目录算。
      </p>
    </section>

    <PolicyGroups
      :model-value="d"
      :defaults="defaults"
      :sources="sources"
      :extensions="extensions"
      :errors="errors"
      :disabled="disabled"
      @update:model-value="emit('update:modelValue', $event)"
    />
  </div>
</template>

<style scoped>
.sf {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.sf-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
.sf-section.is-invalid {
  border-color: color-mix(in srgb, var(--state-error) 55%, var(--m-line));
}
.sf-field {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}
.sf-field .m-input {
  flex: 1;
  min-width: 200px;
}
.sf-label {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.sf-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
}
.sf-switch {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sf-hint {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sf-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
</style>
