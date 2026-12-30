import type { ModelGraphData, WeightsSummary } from '@luml/experiments'
import type { AgentSessionRecord, KernelReport, PresentAgent } from '@/flow/api/types'

export type { KernelState, OpenFlow, OpenFlowsListing, OpenFlowsTotals } from '@/flow/api/types'

export interface WorkspaceFlow {
  name: string
  path: string
  relative_path: string
  is_symlink: boolean
  /** Part of the experiment store: no rename, move or delete. */
  read_only?: boolean
}

export interface WorkspaceFolder {
  modified_at: string
  is_symlink: boolean
  read_only?: boolean
  name: string
  path: string
}

export interface WorkspaceFile extends WorkspaceFolder {
  size: number | null
}

export interface ArchiveFile {
  name: string
  size: number
}

export interface ArchiveInspection {
  kind: 'experiment' | 'model' | 'dataset' | 'unknown'
  manifest: Record<string, unknown> | null
  files: ArchiveFile[]
  weights_summary?: WeightsSummary
  model_graph?: ModelGraphData
  /** The version of the archive the listing describes; absent when it is not a tar. */
  version?: string
  splits?: {
    subset: string
    name: string
    format: 'parquet' | 'csv' | 'arrow'
    files: string[]
    num_rows: number | null
  }[]
  variant?: 'tabular' | 'hf' | null
}

export interface WorkspaceFileLock {
  path: string
  actor: string | null
  label: string
  last: number
}

export interface FileRevision {
  mtime_ns: string
  revision: string
}

export type WorkspaceSortKey = 'name' | 'size' | 'modified' | 'type'
export type WorkspaceSort = 'default' | WorkspaceSortKey | `-${WorkspaceSortKey}`

export interface WorkspaceListing {
  directory: string
  flows: WorkspaceFlow[]
  folders: WorkspaceFolder[]
  files: WorkspaceFile[]
  total: number
  next_offset: number | null
  /** The directory is inside the experiment store: nothing can be created in it. */
  read_only?: boolean
}

export interface CreatedFlow {
  flow: string
  path: string
  warnings: string[]
}

export interface RenamedFlow {
  renamed: string
  path: string
  from: string
}

export interface DeletedFlow {
  deleted: string
  path: string
}

export interface RepairedFlow {
  flow: string
  path: string
  repaired: boolean
  backup: string | null
  /** The journal was cut short after `kept_through`, not only its backward lines left out. */
  truncated: boolean
  kept_through: number
  /** The checked-out lane: its cells and flow.yaml are read back from disk. */
  checked_out: string
  /** Other lanes the left-out entries changed: those changes are only in the backup. */
  lost_lanes: string[]
  /** Some left-out entries name no lane, so other lanes may have lost changes too. */
  lost_unknown: boolean
  /** How many entries were left out and where the original journal is kept. */
  message: string
  dropped: { step: number; actor: string; intent: string }[]
}

export interface DuplicatedFlow {
  flow: string
  path: string
}

export interface BranchLastIntent {
  ts: string
  step: number
}

export interface BranchRecord {
  branch: string
  branch_id: string
  parent: string | null
  forked_at_step: number
  parent_step: number | null
  archived: boolean
  checked_out: boolean
  cells: number
  head_step: number
  newest_step: number
  last_intent: BranchLastIntent | null
  agent: string | null
}

export interface BranchTree {
  flow: string
  branch: string
  agent_sessions: AgentSessionRecord[]
  present_agents?: PresentAgent[]
  branches: BranchRecord[]
}

export interface SwitchedBranch {
  branch: string
}

export interface ForkedBranch {
  branch: string
  from_branch: string
}

export interface RewoundBranch {
  rewound_branch: string
  to_step: number
  cells: number
}

export interface CheckpointedBranch {
  branch: string
  step: number
  intent: string
  ts: string
  settled: boolean
}

export interface EndedAgentSession {
  flow: string
  actor: string
  label: string
}

export interface CellContextPayload {
  flow: string
  branch: string
  slug: string
  text: string
}

export interface UnplannedRunTarget {
  target: string
  error: string
}

export interface RanLane {
  path: string
  branch: string
  target: string
  targets: string[]
  executed: string[]
  cached: string[]
  pruned: string[]
  failed: string | null
  failures: string[]
  unplanned: UnplannedRunTarget[]
  abandoned: boolean
}

export interface CancelledRun {
  branch: string
  left: number
  stopped: boolean
  awaiting: number
}

export interface RanCell {
  path: string
  branch: string
  target: string
  executed: string[]
  cached: string[]
  pruned: string[]
  failed: string | null
  abandoned: boolean
}

export type CellStaleState = 'synced' | 'unsynced' | 'unmaterialized' | 'failed'

export type FlowReactivity = 'lazy' | 'auto'

export interface FlowSettingsReport {
  reactivity: FlowReactivity
  eager_cost_threshold_s: number
}

export interface SavedSettings {
  flow: string
  settings: FlowSettingsReport
}

export interface OpenedFlow {
  flow: string
  flow_id: string
  path: string
  kernel?: KernelReport
}

export interface RestartedKernel {
  flow: string
  kernel: KernelReport
}

export interface TableBlock {
  block: 'table'
  columns: string[]
  dtypes: string[]
  rows: (string | number | boolean | null)[][]
  total_rows: number
  total_columns: number
}

export interface SeriesBlock {
  block: 'series'
  name: string
  points: [number, number | null][]
  total_points: number
}

export interface ImageBlock {
  block: 'image'
  mime: string
  data: string
}

export interface MarkdownBlock {
  block: 'markdown'
  text: string
}

export interface KvBlock {
  block: 'kv'
  entries: Record<string, string | number | boolean | null>
}

export interface FileBlock {
  block: 'file'
  name: string
  size: number
  content_type: string
}

export interface TrackerPanelBlock {
  block: 'media' | 'distribution'
  experiment_id: string
  store: string
  key: string
}

export type PreviewBlock =
  | TrackerPanelBlock
  | TableBlock
  | SeriesBlock
  | ImageBlock
  | MarkdownBlock
  | KvBlock
  | FileBlock

export interface StoredPreview {
  schema: number
  kind: string
  blocks: PreviewBlock[]
  truncated: boolean
}

export type AssetTrackerState = 'ok' | 'missing' | 'unreachable'

export interface AssetTracker {
  id: string
  group_id: string | null
  group: string
  state: AssetTrackerState
  url: string | null
  store: string
  tags: string[]
  sentence: string
  recorded_step: number | null
}

export interface AssetPage {
  slug: string
  output: string
  kind: string
  page: {
    columns: string[]
    dtypes: string[]
    rows: (string | number | boolean | null)[][]
    offset: number
    total_rows: number
    total_columns: number
  }
}

export interface AssetPreview {
  flow: string
  branch: string
  slug: string
  output: string
  state: CellStaleState
  kind: string | null
  size: number | null
  persisted: boolean | null
  preview: StoredPreview | null
  tracker: AssetTracker | null
}

export interface CellSummary {
  slug: string
  state: CellStaleState
  primary: string | null
  kinds: Record<string, string>
  consumes: Record<string, string>
  cost_seconds: number | null
  causes: string[]
  reused: boolean
  changed_step: number
  order: string
  mat_id: string | null
  /** A class with only a docstring: prose, not code. */
  note?: boolean
  /** Why reactivity left this stale cell for you to run, when it did. */
  auto_declined?: CellAutoDeclined | null
}

export interface CellAutoDeclined {
  reason:
    | 'blocked'
    | 'never-timed'
    | 'too-expensive'
    | 'dangling-experiment'
    | 'unresolvable-reference'
    | 'refresh-failed'
  estimate_seconds: number
  untimed: string[]
  detail?: string
}

export interface CellsPage {
  flow: string
  branch: string
  cells: CellSummary[]
}

export interface RenamedCell {
  slug: string
  renamed_from: string
  branch: string
}

export interface CellDetail {
  slug: string
  branch: string
  definition_hash: string
  source: string
  /** The class docstring, dedented; a note cell's prose. */
  doc?: string
}

export interface CellLogs {
  flow: string
  branch: string
  slug: string
  state: CellStaleState | null
  logs: string | null
}

export interface EditedCellFlag {
  code: string
  detail: string | null
}

export interface EditedCell {
  slug: string
  branch: string
  definition_hash: string
  written_to_files: boolean
  flags: EditedCellFlag[]
}

export interface NewCell {
  slug: string
  branch: string
}

export interface DeletedCell {
  slug: string
  branch: string
}

export interface JournalTransactionOp {
  op: string
  step?: number | null
}

export interface JournalTransaction {
  step: number
  ts: string
  actor: string
  intent: string
  offline: boolean
  settled: boolean
  branch: string | null
  ops: JournalTransactionOp[]
}

export interface JournalPage {
  flow: string
  path: string
  cursor: number
  transactions: JournalTransaction[]
}
