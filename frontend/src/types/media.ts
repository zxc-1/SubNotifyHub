// types/media.ts —— 原生媒体后端的类型别名
// 结构全部来自生成文件 media.generated.ts（pnpm gen:media-types），这里只起好记的名字，
// 不手写字段；后端改了字段，重新生成后 vue-tsc 会在用到的地方报错。
import type { components } from './media.generated'

type Schemas = components['schemas']

export type CapabilitiesView = Schemas['CapabilitiesView']
export type FeatureView = Schemas['FeatureView']
export type BindingView = Schemas['BindingView']
export type HealthView = Schemas['HealthView']
export type QueueView = Schemas['QueueView']
export type QueueHistoryEntry = Schemas['QueueHistoryEntry']

export type JobView = Schemas['JobView']
export type JobEffects = Schemas['JobEffects']
export type JobPostprocess = Schemas['JobPostprocess']
export type ContextView = Schemas['ContextView']
export type ReceiptView = Schemas['ReceiptView']
export type EventView = Schemas['EventView']
export type JobPage = Schemas['LivePage_JobView_']
export type EventPage = Schemas['Page_EventView_']

export type TaskCenterSummary = Schemas['TaskCenterSummary']
export type TaskCenterMediaJob = Schemas['TaskCenterMediaJob']
export type TaskCenterRapidTask = Schemas['TaskCenterRapidTask']
export type TaskCenterDedupTask = Schemas['TaskCenterDedupTask']
export type TaskCenterWarning = Schemas['TaskCenterWarning']
export type MediaTaskCursorPage = Schemas['CursorTasks_TaskCenterMediaJob_']
export type RapidTaskCursorPage = Schemas['CursorTasks_TaskCenterRapidTask_']
export type DedupTaskPage = Schemas['DedupTasks']
export type UnavailableTaskPage = Schemas['UnavailableTasks']
export type MediaTaskActionReceipt = Schemas['MediaTaskActionReceipt']
export type RapidRetryReceipt = Schemas['RapidRetryReceipt']
export type DedupCancelReceipt = Schemas['DedupCancelReceipt']

export type DeliveryView = Schemas['DeliveryView']
export type DeliverySummary = Schemas['DeliverySummary']
export type DeliveryPartView = Schemas['DeliveryPartView']
export type DeliveryReceipt = Schemas['DeliveryReceipt']
export type DeliveryPage = Schemas['LivePage_DeliveryView_']

export type ConfigView = Schemas['ConfigView']
export type MediaConfig = Schemas['MediaConfig']
export type JobsConfig = Schemas['JobsConfig']
export type Pan115Config = Schemas['Pan115Config']

export type TaskEngine = 'media' | 'rapid' | 'dedup'

// 订阅（P1）。SubscriptionView 的 policy / selection / schedule / target 在合同里是不带结构的 dict，
// 读的时候按下面的输入模型理解（policy 是套上全局默认之后的生效值，见 subscriptionView.ts）。
export type SubscriptionView = Schemas['SubscriptionView']
export type SubscriptionPage = Schemas['LivePage_SubscriptionView_']
export type SubscriptionCreate = Schemas['SubscriptionCreate']
/**
 * 新建订阅的请求体。生成器把带默认值的字段都标成了必填（响应里确实总有），请求体不能照搬：
 * 策略里显式给出的字段就不再跟随全局默认，所以除了作品本身，字段一律可以不传；策略分组给 null
 * 表示切回跟随默认（后端 _definition_policy）。
 */
export type SubscriptionCreateBody = Pick<SubscriptionCreate, 'media_type' | 'tmdb_id' | 'title'> &
  Partial<
    Pick<
      SubscriptionCreate,
      | 'display_name'
      | 'target'
      | 'variant'
      | 'selection'
      | 'schedule'
      | 'lifecycle'
      | 'strm_profile_id'
      | 'run_immediately'
    >
  > & { policy?: PolicyChanges }
/** 订阅策略的改动：只放用户改过的分组；null 表示这一组切回跟随默认 */
export type PolicyChanges = {
  [K in keyof SubscriptionPolicyInput]?: SubscriptionPolicyInput[K] | null
}
export type SubscriptionPatch = Schemas['Patch']
export type SubscriptionCreateResult = Schemas['CreateResult']
export type SubscriptionPolicyInput = Schemas['SubscriptionPolicy-Input']
export type SubscriptionPolicy = Schemas['SubscriptionPolicy-Output']
export type SubscriptionQuality = Schemas['SubscriptionQuality']
export type LegacyQualityScoring = Schemas['LegacyQualityScoring']
export type FileFilter = Schemas['FileFilter']
export type SpaceGuard = Schemas['SpaceGuard']
export type ValidationBudgetOverride = Schemas['ValidationBudgetOverride']
export type SubscriptionSchedule = Schemas['SubscriptionSchedule']
export type SubscriptionTarget = Schemas['SubscriptionTarget']
export type SubscriptionTargetInput = Schemas['SubscriptionTargetInput']
export type SubscriptionDefaultsView = Schemas['SubscriptionDefaultsView']
export type SubscriptionItemView = Schemas['SubscriptionItemView']
export type SubscriptionItemPage = Schemas['Page_SubscriptionItemView_']
/** /subscriptions/{id}/runs：订阅的运行记录（任务），不带 event_cursor */
export type SubscriptionRunPage = Schemas['Page_JobView_']
export type ManualSourcesView = Schemas['ManualSourcesView']
export type ManualSourceView = Schemas['ManualSourceView']
export type ManualSourceChange = Schemas['ManualSourceChange']
export type SourceAdd = Schemas['SourceAdd']
export type SourcePatch = Schemas['SourcePatch']
export type BatchEditResult = Schemas['BatchEditResult']
export type BatchRunPage = Schemas['BatchRunPage']
export type BatchRunItem = Schemas['BatchRunItem']
export type RefetchScope = Schemas['RefetchScope']
/** 归档清理的预览。合同里另有一个同名 Preview（STRM 预览的请求体），生成器把两个分成了 -Input / -Output */
export type CleanupPreview = Schemas['Preview-Output']
export type SearchSummary = Schemas['_Summary']
export type SearchSourceOutcome = Schemas['_Outcome']
export type SearchCandidate = Schemas['_Candidate']
export type SearchCandidatePage = Schemas['_Page__Candidate_']
export type JobReceipt = Schemas['_JobReceipt']
export type CatalogTitle = Schemas['CatalogTitle']
export type CatalogPage = Schemas['Page_CatalogTitle_']
export type CatalogSeason = Schemas['CatalogSeason']
export type CatalogSeasonSummary = Schemas['CatalogSeasonSummary']
export type SubscriptionRecommendation = Schemas['SubscriptionRecommendation']
export type SubscriptionRecommendations = Schemas['SubscriptionRecommendations']
export type CloudAccountView = Schemas['CloudAccountView']
/** /directories 的一项（文件夹或文件） */
export type DirEntry = Schemas['_Entry']
export type DirPage = Schemas['Page__Entry_']
export type DirectoryPreviewRequest = Schemas['DirectoryPreviewRequest']
/** 目录动作冻结的计划（GET /directory-actions/{preview_job_id}） */
export type DirectoryPlan = Schemas['DirectoryPreviewView']
export type DirectoryChange = Schemas['DirectoryChangeView']
export type StrmProfileView = Schemas['ProfileView']
export type StrmProfilePage = Schemas['Page_ProfileView_']

// ---- 订阅设置、TMDB 智能目录（P1b） ----
export type SubscriptionDefaults = Schemas['SubscriptionDefaults']
export type SubscriptionCleanupConfig = Schemas['SubscriptionCleanupConfig']
export type OrganizationConfig = Schemas['OrganizationConfig-Output']
export type ValidationBudget = Schemas['ValidationBudget']
export type SearchSourceWarning = Schemas['SearchSourceWarning']
export type CloudAccountPatch = Schemas['CloudAccountPatch']
export type OrganizationReference = Schemas['ReferenceView']
export type OrganizationDictionary = Schemas['DictionaryView']
export type DictionaryEntry = Schemas['DictionaryEntry']
export type LegacyRulesView = Schemas['LegacyRulesView']
/** TMDB 智能目录的一条（MediaHelp 旧格式）；读回来是 -Output，写回去是 -Input，字段一样 */
export type LegacyDirectory = Schemas['LegacyDirectory-Output']
export type LegacyDirectoryInput = Schemas['LegacyDirectory-Input']
export type OrganizationImportBody = Schemas['ImportBody']
export type OrganizationImportView = Schemas['ImportView']
export type OrganizationImportReport = Schemas['ImportReport']
export type OrganizationExportView = Schemas['ExportView']
export type OrganizationRulePage = Schemas['RulePage']

// ---- STRM（P2a） ----
export type StrmTaskView = Schemas['StrmTaskView']
export type StrmTaskPage = Schemas['Page_StrmTaskView_']
export type StrmTaskDefinition = Schemas['StrmTaskDefinition']
export type StrmTaskPatch = Schemas['TaskPatch']
export type StrmTaskMapping = Schemas['TaskMapping']
export type StrmTaskHistoryPage = Schemas['Page_JobView_']
export type StrmArtifactView = Schemas['ArtifactView']
export type StrmArtifactPage = Schemas['Page_ArtifactView_']
export type StrmArtifactState = StrmArtifactView['state']
export type StrmRunMode = Schemas['Run']['mode']
export type SharePlaybackCopy = Schemas['ReceivedCopy']
export type SharePlaybackReceivePage = Schemas['ReceivePage']
export type SharePlaybackGrantList = Schemas['GrantList']
export type SharePlaybackGrant = Schemas['GrantView']
export type StrmUrlParameterView = Schemas['StrmUrlParameterView']

// ---- 集成总线的原生卡片（P2b） ----
export type EmbyServerView = Schemas['EmbyServerView']
export type EmbyServerSettings = Schemas['EmbyServerSettings']
export type EmbyEvent = EmbyServerView['events'][number]
export type EmbyItemSyncView = Schemas['EmbyItemSyncView']
export type CloudAccountCreate = Schemas['CloudAccountCreate']
export type CloudAccountUsageView = Schemas['CloudAccountUsageView']
export type CloudAccountUsageItem = Schemas['CloudAccountUsageItem']
export type CloudProvider = CloudAccountView['provider_id']
export type RecyclePasswordView = Schemas['PasswordView']
export type NotificationStatus = Schemas['NotificationStatus']
export type NotificationFeatureView = Schemas['NotificationFeatureView']
export type NotificationTestResult = Schemas['NotificationTestResult']
export type NotificationChannel = NonNullable<Schemas['NotificationTest']['channel']>
export type SearchConfig = Schemas['SearchConfig']
export type Re0Config = Schemas['Re0Config']
export type UnlockBudget = Schemas['UnlockBudget']
export type Re0Account = Schemas['_Account']
export type Re0Authorization = Schemas['_Authorization']
export type Re0Disconnect = Schemas['_Disconnect']
export type SearchCredentialFields = Schemas['_CredentialFields']
export type SearchCredentialResponse = Schemas['_CredentialResponse']
export type SearchSourcePage = Schemas['_Page__Source_']
export type SearchSourceStatus = Schemas['_Source']
