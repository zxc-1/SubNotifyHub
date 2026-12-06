<script setup lang="ts">
// features/subscriptions/settings/components/CleanupDefaults.vue —— 订阅设置的「清理」一块（设计 6.2「设置」）
// 后端事实（services/media_workflows/config.py 的 SubscriptionCleanupConfig.archive_for、
// subscription_lifecycle.py 的 expire_inactive）：
// - 归档订阅时按这里删文件（在订阅详情里归档还能另外选），默认都留着。
// - 按账号时，单独设过的账号网盘文件和 STRM 一起删或一起留，没设的按上面两个开关；所有账号一样时不看这张表
//   （表留着，切回按账号还在）。
// - 多少天没有新文件就自动归档订阅，自动归档也按上面删文件；空着是不自动归档，调度暂停时不跑。
// 「换成更好的版本」那几项在质量一块（设计 6.2），不在这里。
import { computed } from 'vue'
import OptionalNumber from '@/features/media/components/OptionalNumber.vue'
import type { CloudAccountView } from '@/types/media'
import type { SettingsDraft } from '../settingsDraft'
import AccountOverrides from './AccountOverrides.vue'

type Cleanup = SettingsDraft['cleanup']

const props = withDefaults(
  defineProps<{ modelValue: Cleanup; accounts: CloudAccountView[]; disabled?: boolean }>(),
  { disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [value: Cleanup] }>()

function update(patch: Partial<Cleanup>): void {
  emit('update:modelValue', { ...props.modelValue, ...patch })
}

const MODES: Array<{ value: Cleanup['mode']; label: string }> = [
  { value: 'global', label: '所有账号一样' },
  { value: 'per_account', label: '按账号' },
]

/** 全局怎么删，写进「跟随全局」的提示 */
const archiveSummary = computed(() => {
  const { archive_cloud: cloud, archive_strm: strm } = props.modelValue
  if (cloud && strm) return '删网盘文件和 STRM'
  if (cloud) return '删网盘文件、留 STRM'
  if (strm) return '留网盘文件、删 STRM'
  return '都留着'
})
const perAccount = computed(() => props.modelValue.mode === 'per_account')

function onSwitch(key: 'archive_cloud' | 'archive_strm', event: Event): void {
  update({ [key]: (event.target as HTMLInputElement).checked })
}
</script>

<template>
  <div class="cd">
    <div class="ss-row">
      <span class="ss-label">归档时</span>
      <div class="ss-control">
        <div class="m-seg is-sm" role="radiogroup" aria-label="归档清理按全局还是按账号">
          <button
            v-for="m in MODES"
            :key="m.value"
            type="button"
            role="radio"
            :class="{ 'is-active': modelValue.mode === m.value }"
            :aria-checked="modelValue.mode === m.value"
            :data-cleanup-mode="m.value"
            :disabled="disabled"
            @click="update({ mode: m.value })"
          >
            {{ m.label }}
          </button>
        </div>
        <div class="ss-inline">
          <span v-if="perAccount" class="cd-sub">没单独设的账号：</span>
          <label class="ss-switch">
            <input
              type="checkbox"
              role="switch"
              class="m-switch"
              data-field="archive_cloud"
              :checked="modelValue.archive_cloud"
              :disabled="disabled"
              @change="onSwitch('archive_cloud', $event)"
            />
            删网盘文件
          </label>
          <label class="ss-switch">
            <input
              type="checkbox"
              role="switch"
              class="m-switch"
              data-field="archive_strm"
              :checked="modelValue.archive_strm"
              :disabled="disabled"
              @change="onSwitch('archive_strm', $event)"
            />
            删 STRM
          </label>
        </div>
        <template v-if="perAccount">
          <AccountOverrides
            data-test="cleanup-accounts"
            :accounts="accounts"
            :model-value="modelValue.accounts"
            on="删"
            off="留"
            :fallback="archiveSummary"
            :disabled="disabled"
            @update:model-value="update({ accounts: $event })"
          />
          <p class="ss-note">选「删」的账号，网盘文件和 STRM 都删；选「留」的都留着。</p>
        </template>
        <p class="ss-note">归档订阅时按这里删文件，在订阅详情里归档时还能另外选。默认都留着。</p>
      </div>
    </div>

    <div class="ss-row">
      <span class="ss-label">自动归档</span>
      <div class="ss-control">
        <label class="ss-num">
          多少天没有新文件就归档
          <OptionalNumber
            data-field="inactive_days"
            :model-value="modelValue.inactive_days"
            placeholder="不自动"
            :disabled="disabled"
            @update:model-value="update({ inactive_days: $event })"
          />
          天
        </label>
        <p class="ss-note">空着是不自动归档。自动归档的订阅也按上面删文件；调度暂停时不跑。</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cd {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.cd-sub {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
</style>
