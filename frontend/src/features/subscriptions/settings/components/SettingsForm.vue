<script setup lang="ts">
// features/subscriptions/settings/components/SettingsForm.vue —— 订阅·设置：新订阅的默认值（设计 6.2「设置」）
// 宽屏左边是分区目录（改过的打点、有错的标红，点了滚到那一块），右边是各分区，底部是吸底保存条：
// 改了几项、要改的分区（点了跳过去）、恢复默认、撤销修改、保存。读写走 useSettingsForm。
// 只读（订阅仍由 MediaHelp 管）时控件都置灰，没有保存条。
import { computed, onMounted } from 'vue'
import ErrorCard from '@/components/ErrorCard.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { cooldownText } from '@/api/media/cooldown'
import { describeMediaError } from '@/api/media/errors'
import { useConfirm } from '@/composables/useConfirm'
import ByteSize from '@/features/media/components/ByteSize.vue'
import CloudDirPicker from '@/features/media/components/CloudDirPicker.vue'
import CronField from '@/features/media/components/CronField.vue'
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import RevisionConflict from '@/features/media/components/RevisionConflict.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import AccountDefaultDirs from './AccountDefaultDirs.vue'
import AccountOverrides from './AccountOverrides.vue'
import CleanupDefaults from './CleanupDefaults.vue'
import SearchDefaults, { type SearchPart } from './SearchDefaults.vue'
import SettingsBlock from './SettingsBlock.vue'
import FileFilterFields from '../../components/FileFilterFields.vue'
import QualityPolicy from '../../components/QualityPolicy.vue'
import type { SourceOption } from '../../subscriptionForm'
import type { SeasonFormat, SettingsSection, YearStrategy } from '../settingsDraft'
import { useSettingsForm } from '../useSettingsForm'

const props = withDefaults(
  defineProps<{
    /** 能力表的搜索来源（sourceOptions） */
    sources: SourceOption[]
    /** 能力表的 source_providers */
    providers: string[]
    readOnly?: boolean
  }>(),
  { readOnly: false },
)

const form = useSettingsForm()
const {
  draft,
  globalValidation,
  accounts,
  extensions,
  loadError,
  saveError,
  warnings,
  saving,
  conflict,
  dirty,
  dirtySections,
  sectionErrors,
  cooldown,
  canSave,
  conflictLabels,
  unknownIntent,
} = form
const { confirm } = useConfirm()
onMounted(() => void form.load())

const disabled = computed(() => props.readOnly)

const SECTIONS: Array<{ id: SettingsSection; title: string; hint: string }> = [
  { id: 'target', title: '默认目标', hint: '新建订阅时默认存到哪个网盘目录，新建时可以改' },
  { id: 'schedule', title: '默认定时', hint: '新建订阅时打开定时，默认用这里的' },
  { id: 'search', title: '搜索', hint: '新订阅默认从哪些来源找、怎么验链' },
  { id: 'files', title: '文件', hint: '只收这些格式、这个大小范围里的文件' },
  {
    id: 'quality',
    title: '质量',
    hint: '分辨率下限、排除项、优先顺序；有了更好的版本换不换',
  },
  { id: 'space', title: '剩余空间', hint: '网盘剩余空间不够时不转存' },
  { id: 'organize', title: '整理', hint: '剧集的季目录怎么命名、目录名写哪一年' },
  { id: 'cleanup', title: '清理', hint: '归档订阅时删不删文件；多久没新文件自动归档' },
]
const titleOf = (id: SettingsSection) => SECTIONS.find((s) => s.id === id)?.title ?? id
const errorSections = computed(() => SECTIONS.filter((s) => sectionErrors.value[s.id]))

function jump(id: SettingsSection): void {
  const el = document.getElementById(`ss-${id}`)
  if (!el) return
  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  el.scrollIntoView?.({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  el.focus({ preventScroll: true })
}

// ---- 搜索：几个字段合成一块交给 SearchDefaults ----
const searchPart = computed<SearchPart | null>(() => {
  const d = draft.value
  if (!d) return null
  return {
    search_sources: d.search_sources,
    search_keywords: d.search_keywords,
    validation: d.validation,
    enable_rapid: d.enable_rapid,
    source_providers: d.source_providers,
  }
})

function onSearch(part: SearchPart): void {
  if (draft.value) Object.assign(draft.value, part)
}

// ---- 质量里的「换成更好的版本」（字段在 cleanup 里） ----
const upgradeSummary = computed(() => {
  const c = draft.value?.cleanup
  if (!c || (!c.upgrade_cloud && !c.upgrade_strm)) return '不换'
  if (c.upgrade_cloud && c.upgrade_strm) return '换，删旧的网盘文件和 STRM'
  return c.upgrade_cloud ? '换，删旧的网盘文件' : '换，删旧的 STRM'
})

function onUpgrade(key: 'upgrade_cloud' | 'upgrade_strm', event: Event): void {
  if (draft.value) draft.value.cleanup[key] = (event.target as HTMLInputElement).checked
}

// ---- 整理 ----
const SEASON_FORMATS: Array<{ value: SeasonFormat; example: string; note: string }> = [
  { value: 'season_padded', example: 'Season 01', note: '英文，补零' },
  { value: 'season_simple', example: 'Season 1', note: '英文' },
  { value: 'chinese_season', example: '第1季', note: '中文' },
  { value: 'short_padded', example: 'S01', note: '缩写，补零' },
  { value: 'chinese_simple', example: '季1', note: '中文简写' },
]
const YEAR_STRATEGIES: Array<{ value: YearStrategy; label: string; note: string }> = [
  {
    value: 'first_air_date',
    label: '首播年',
    note: '每一季都写第一季首播的年份，例如「绝命毒师 (2008)」。',
  },
  {
    value: 'season_year',
    label: '当季年',
    note: '写这一季播出的年份，例如第 5 季写 2012；TMDB 没有这一季的年份时用首播年。',
  },
]
const yearNote = computed(
  () => YEAR_STRATEGIES.find((y) => y.value === draft.value?.year_strategy)?.note ?? '',
)

// ---- 定时 ----
const TIMEZONES = [
  'Asia/Shanghai',
  'Asia/Hong_Kong',
  'Asia/Taipei',
  'Asia/Tokyo',
  'Asia/Singapore',
  'UTC',
  'Europe/London',
  'America/New_York',
  'America/Los_Angeles',
]

// ---- 保存条 ----
async function onRestore(): Promise<void> {
  const ok = await confirm({
    title: '恢复默认？',
    message:
      '这一页改回后端的默认值：不设默认目录、每 6 小时、来源和验链按全局、不限格式和大小、' +
      '不检查剩余空间、季目录 Season 01、归档时文件都留着。账号各自的默认目录不变。点「保存」才生效。',
    okText: '恢复默认',
  })
  if (ok) form.restoreDefaults()
}
</script>

<template>
  <div class="ss">
    <div v-if="loadError" data-test="settings-load-error">
      <ErrorCard
        title="订阅设置没读到"
        :message="describeMediaError(loadError).message"
        :retry="() => void form.load()"
      />
    </div>
    <LoadingCard v-else-if="!draft || !searchPart" message="正在读取订阅设置…" />
    <div v-else class="ss-layout">
      <nav class="ss-index" aria-label="订阅设置的分区">
        <button
          v-for="s in SECTIONS"
          :key="s.id"
          type="button"
          class="ss-index-item"
          :class="{ 'is-dirty': dirtySections.has(s.id), 'is-error': !!sectionErrors[s.id] }"
          :data-jump="s.id"
          @click="jump(s.id)"
        >
          <span>{{ s.title }}</span>
          <i class="ss-index-dot" aria-hidden="true" />
          <span v-if="sectionErrors[s.id]" class="sr-only">有要改的</span>
          <span v-else-if="dirtySections.has(s.id)" class="sr-only">改过</span>
        </button>
      </nav>

      <form class="ss-form" novalidate @submit.prevent="form.save()">
        <UnknownOutcome
          v-if="unknownIntent"
          :description="unknownIntent.description"
          can-resend
          :busy="saving"
          @resend="form.resend()"
          @dismiss="form.dismissUnknown()"
        />
        <RevisionConflict
          v-if="conflict"
          :fields="conflictLabels"
          :busy="saving"
          @reload="form.reloadLatest()"
          @overwrite="form.overwrite()"
        />
        <ErrorDetail v-if="saveError" :error="saveError" />

        <SettingsBlock
          section="target"
          :title="SECTIONS[0].title"
          :hint="SECTIONS[0].hint"
          :error="sectionErrors.target"
        >
          <div class="ss-row">
            <span class="ss-label">新订阅存到</span>
            <div class="ss-control">
              <CloudDirPicker
                :accounts="accounts"
                :model-value="draft.target"
                :disabled="disabled"
                @update:model-value="draft.target = $event"
              />
              <div v-if="draft.target" class="ss-inline">
                <button
                  type="button"
                  class="m-btn m-btn-sm m-btn-ghost"
                  data-test="clear-target"
                  :disabled="disabled"
                  @click="draft.target = null"
                >
                  不设默认
                </button>
              </div>
              <p v-else class="ss-note" data-test="no-target">
                没设默认：新建订阅时要自己选账号和目录。
              </p>
            </div>
          </div>
          <div class="ss-row ss-divided">
            <span class="ss-label">每个账号的默认目录</span>
            <div class="ss-control">
              <p class="ss-note">
                新建订阅、STRM、整理里换到这个账号时，目录先停在这里。选了就保存，不用点下面的保存。
              </p>
              <AccountDefaultDirs
                :accounts="accounts"
                :disabled="disabled"
                @updated="form.replaceAccount"
                @reload="form.reloadAccounts()"
              />
            </div>
          </div>
        </SettingsBlock>

        <SettingsBlock
          section="schedule"
          :title="SECTIONS[1].title"
          :hint="SECTIONS[1].hint"
          :error="sectionErrors.schedule"
        >
          <div class="ss-row">
            <span class="ss-label">多久找一次</span>
            <div class="ss-control">
              <CronField
                :model-value="draft.cron"
                label="默认定时"
                hide-next
                :disabled="disabled"
                @update:model-value="draft.cron = $event"
              />
            </div>
          </div>
          <div class="ss-row">
            <span class="ss-label">时区</span>
            <div class="ss-control">
              <input
                v-model.trim="draft.timezone"
                class="m-input ss-timezone"
                data-field="timezone"
                list="ss-timezones"
                spellcheck="false"
                aria-label="时区"
                :disabled="disabled"
              />
              <datalist id="ss-timezones">
                <option v-for="z in TIMEZONES" :key="z" :value="z" />
              </datalist>
              <p class="ss-note">定时按这个时区算；STRM 分享播放的定时清理也用它。</p>
            </div>
          </div>
        </SettingsBlock>

        <SettingsBlock
          section="search"
          :title="SECTIONS[2].title"
          :hint="SECTIONS[2].hint"
          :error="sectionErrors.search"
        >
          <SearchDefaults
            :model-value="searchPart"
            :sources="sources"
            :providers="providers"
            :global-validation="globalValidation"
            :warnings="warnings"
            :disabled="disabled"
            @update:model-value="onSearch"
          />
        </SettingsBlock>

        <SettingsBlock
          section="files"
          :title="SECTIONS[3].title"
          :hint="SECTIONS[3].hint"
          :error="sectionErrors.files"
        >
          <FileFilterFields
            :model-value="draft.files"
            :extensions="extensions"
            :disabled="disabled"
            @update:model-value="draft.files = $event"
          />
        </SettingsBlock>

        <SettingsBlock
          section="quality"
          :title="SECTIONS[4].title"
          :hint="SECTIONS[4].hint"
          :error="sectionErrors.quality"
        >
          <QualityPolicy
            :model-value="draft.quality"
            :disabled="disabled"
            @update:model-value="draft.quality = $event"
          />
          <div class="ss-row ss-divided">
            <span class="ss-label">换成更好的版本</span>
            <div class="ss-control">
              <div class="ss-inline">
                <label class="ss-switch">
                  <input
                    type="checkbox"
                    role="switch"
                    class="m-switch"
                    data-field="upgrade_cloud"
                    :checked="draft.cleanup.upgrade_cloud"
                    :disabled="disabled"
                    @change="onUpgrade('upgrade_cloud', $event)"
                  />
                  删旧的网盘文件
                </label>
                <label class="ss-switch">
                  <input
                    type="checkbox"
                    role="switch"
                    class="m-switch"
                    data-field="upgrade_strm"
                    :checked="draft.cleanup.upgrade_strm"
                    :disabled="disabled"
                    @change="onUpgrade('upgrade_strm', $event)"
                  />
                  删旧的 STRM
                </label>
              </div>
              <p class="ss-note">
                开了任一项，已经保存的集也会接着找更好的版本，新版本核验成功后删掉旧的；两项都关是不换。
              </p>
              <AccountOverrides
                data-test="upgrade-accounts"
                :accounts="accounts"
                :model-value="draft.cleanup.upgrade_accounts"
                on="换"
                off="不换"
                :fallback="upgradeSummary"
                :disabled="disabled"
                @update:model-value="draft.cleanup.upgrade_accounts = $event"
              />
              <p class="ss-note">按账号选「换」时网盘文件和 STRM 的旧版本都删。</p>
            </div>
          </div>
        </SettingsBlock>

        <SettingsBlock
          section="space"
          :title="SECTIONS[5].title"
          :hint="SECTIONS[5].hint"
          :error="sectionErrors.space"
        >
          <div class="ss-row">
            <span class="ss-label">剩余空间检查</span>
            <div class="ss-control">
              <label class="ss-switch">
                <input
                  v-model="draft.space.enabled"
                  type="checkbox"
                  role="switch"
                  class="m-switch"
                  data-field="space_enabled"
                  :disabled="disabled"
                />
                转存前先看网盘剩余空间
              </label>
              <div v-if="draft.space.enabled" class="ss-inline">
                <span class="ss-num">至少留</span>
                <ByteSize
                  :model-value="draft.space.min_free_bytes || null"
                  label="最小剩余空间"
                  :disabled="disabled"
                  @update:model-value="draft.space.min_free_bytes = $event ?? 0"
                />
              </div>
            </div>
          </div>
        </SettingsBlock>

        <SettingsBlock
          section="organize"
          :title="SECTIONS[6].title"
          :hint="SECTIONS[6].hint"
          :error="sectionErrors.organize"
        >
          <div class="ss-row">
            <span class="ss-label">季目录</span>
            <div class="ss-control">
              <div class="ss-formats" role="radiogroup" aria-label="季目录格式">
                <button
                  v-for="f in SEASON_FORMATS"
                  :key="f.value"
                  type="button"
                  role="radio"
                  class="ss-format"
                  :class="{ 'is-active': draft.season_directory_format === f.value }"
                  :aria-checked="draft.season_directory_format === f.value"
                  :data-season-format="f.value"
                  :disabled="disabled"
                  @click="draft.season_directory_format = f.value"
                >
                  <span class="ss-format-example">{{ f.example }}</span>
                  <small class="ss-format-note">{{ f.note }}</small>
                </button>
              </div>
            </div>
          </div>
          <div class="ss-row">
            <span class="ss-label">目录名里的年份</span>
            <div class="ss-control">
              <div class="m-seg is-sm" role="radiogroup" aria-label="剧集目录名里写哪一年">
                <button
                  v-for="y in YEAR_STRATEGIES"
                  :key="y.value"
                  type="button"
                  role="radio"
                  :class="{ 'is-active': draft.year_strategy === y.value }"
                  :aria-checked="draft.year_strategy === y.value"
                  :data-year-strategy="y.value"
                  :disabled="disabled"
                  @click="draft.year_strategy = y.value"
                >
                  {{ y.label }}
                </button>
              </div>
              <p class="ss-note">{{ yearNote }}</p>
            </div>
          </div>
        </SettingsBlock>

        <SettingsBlock
          section="cleanup"
          :title="SECTIONS[7].title"
          :hint="SECTIONS[7].hint"
          :error="sectionErrors.cleanup"
        >
          <CleanupDefaults
            :model-value="draft.cleanup"
            :accounts="accounts"
            :disabled="disabled"
            @update:model-value="draft.cleanup = $event"
          />
        </SettingsBlock>

        <footer v-if="!readOnly" class="ss-bar">
          <span class="ss-bar-state" data-test="settings-dirty">{{
            dirty.length > 0 ? `改了 ${dirty.length} 项` : '没有改动'
          }}</span>
          <span v-if="errorSections.length > 0" class="ss-bar-errors" data-test="settings-errors">
            要改：
            <button
              v-for="s in errorSections"
              :key="s.id"
              type="button"
              class="ss-bar-link"
              :data-jump="s.id"
              @click="jump(s.id)"
            >
              {{ titleOf(s.id) }}
            </button>
          </span>
          <span class="ss-bar-actions">
            <button
              type="button"
              class="m-btn m-btn-ghost"
              data-test="settings-restore"
              :disabled="saving"
              @click="onRestore"
            >
              恢复默认
            </button>
            <button
              type="button"
              class="m-btn m-btn-ghost"
              data-test="settings-discard"
              :disabled="dirty.length === 0 || saving"
              @click="form.discard()"
            >
              撤销修改
            </button>
            <button
              type="submit"
              class="m-btn m-btn-primary"
              data-test="settings-save"
              :disabled="!canSave"
            >
              {{ saving ? '保存中…' : cooldownText('保存', cooldown) }}
            </button>
          </span>
        </footer>
      </form>
    </div>
  </div>
</template>

<style scoped>
/* 设置页收敛一些：不铺满 1400 的页宽 */
.ss {
  max-width: 1120px;
  margin-top: 16px;
}
.ss-layout {
  display: grid;
  grid-template-columns: 168px minmax(0, 1fr);
  align-items: start;
  gap: 24px;
}
.ss-index {
  position: sticky;
  top: 84px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 4px;
}
.ss-index-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 12px;
  border: 0;
  border-radius: var(--radius-md);
  background: none;
  font: inherit;
  font-size: var(--fs-sm);
  text-align: left;
  color: var(--m-text-2);
  cursor: pointer;
  transition:
    background var(--motion) var(--easing),
    color var(--motion) var(--easing);
}
.ss-index-item:hover {
  background: var(--m-fill-1);
  color: var(--m-text);
}
.ss-index-item:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.ss-index-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: transparent;
}
.ss-index-item.is-dirty .ss-index-dot {
  background: var(--accent);
  box-shadow: 0 0 8px color-mix(in srgb, var(--accent) 70%, transparent);
}
.ss-index-item.is-error {
  color: var(--state-error);
}
.ss-index-item.is-error .ss-index-dot {
  background: var(--state-error);
  box-shadow: none;
}
.ss-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.ss-timezone.ss-timezone {
  width: 220px;
  max-width: 100%;
}
.ss-divided {
  padding-top: 14px;
  border-top: 1px solid var(--m-line);
}
.ss-formats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.ss-format {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 104px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  font: inherit;
  text-align: left;
  color: var(--m-text-2);
  cursor: pointer;
  transition:
    border-color var(--motion) var(--easing),
    background var(--motion) var(--easing);
}
.ss-format:hover:not(:disabled) {
  border-color: var(--m-line-2);
}
.ss-format.is-active {
  color: var(--m-text);
  border-color: color-mix(in srgb, var(--accent) 55%, var(--m-line));
  background: color-mix(in srgb, var(--accent) 12%, transparent);
}
.ss-format:disabled {
  cursor: default;
  opacity: 0.6;
}
.ss-format-example {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: var(--fs-sm);
}
.ss-format-note {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
/* 吸底保存条浮在表单上面：玻璃底，和任务中心·设置一样 */
.ss-bar {
  position: sticky;
  bottom: 12px;
  z-index: 2;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 10px 12px 10px 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--m-line-2);
  background: var(--m-glass-bar);
  backdrop-filter: blur(18px) saturate(1.4);
  -webkit-backdrop-filter: blur(18px) saturate(1.4);
  box-shadow: var(--m-card-shadow-hover);
}
.ss-bar-state {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ss-bar-errors {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.ss-bar-link {
  padding: 0 2px;
  border: 0;
  background: none;
  font: inherit;
  color: var(--state-error);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}
.ss-bar-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-left: auto;
}
@media (max-width: 900px) {
  .ss-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .ss-index {
    display: none;
  }
}
@media (max-width: 768px) {
  .ss-bar {
    bottom: 8px;
    padding: 10px 12px;
  }
  .ss-bar-actions {
    width: 100%;
    justify-content: flex-end;
  }
}
</style>
