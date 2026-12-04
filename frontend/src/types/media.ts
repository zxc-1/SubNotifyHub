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
