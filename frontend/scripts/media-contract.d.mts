// scripts/media-contract.mjs 的类型声明，供单测导入。
export interface OpenApiDocument {
  openapi?: string
  info?: unknown
  paths?: Record<string, Record<string, unknown> | undefined>
  components?: { schemas?: Record<string, unknown>; [key: string]: unknown }
  [key: string]: unknown
}

export interface ContractInfo {
  sha256: string
  paths: number
  operations: number
}

export function pruneToSchemas(spec: OpenApiDocument): OpenApiDocument & {
  paths: Record<string, never>
  components: { schemas: Record<string, unknown> }
}
export function countOperations(spec: OpenApiDocument): number
export function sha256Hex(bytes: string | Uint8Array): string
export function contractHeader(info: ContractInfo): string
export function parseContractHeader(text: string): ContractInfo | null
