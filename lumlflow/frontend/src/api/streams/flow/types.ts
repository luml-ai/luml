import type { WorkspaceFileLock } from '@/api/slices/workspace/workspace.interface'
import type { AgentSessionRecord, PresentAgent } from '@/flow/api/types'

export type MaterializationState = 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Transaction {
  step: number
  ts: string
  actor: string
  intent: string
  offline: boolean
  settled: boolean
  branch: string | null
  ops: unknown[]
}

export interface TransactionFrame {
  channel: 'journal'
  type: 'transaction'
  flow: string
  step: number
  transaction: Transaction
}

export interface KernelFrame {
  channel: 'journal'
  type: 'kernel'
  flow: string
  experiment_id?: string
  store?: string
  event:
    | 'started'
    | 'experiment_started'
    | 'progress'
    | 'materialized'
    | 'failed'
    | 'awaiting'
    | 'kernel_state'
  step: number
  run_id?: string
  slug?: string
  state?: MaterializationState
  cost_seconds?: number
  awaiting?: number
  kernel?: 'running' | 'stopped'
}

export type StateName = 'experiment_removed' | 'refreshing' | 'order_changed'

export interface StateFrame {
  channel: 'journal'
  type: 'state'
  state: StateName
  flow: string
  step: number
  lane?: string
  cell?: string
}

export interface AgentsFrame {
  channel: 'journal'
  type: 'agents'
  flow: string
  step: number
  sessions: AgentSessionRecord[]
}

export interface PresenceFrame {
  channel: 'journal'
  type: 'presence'
  flow: string
  step: number
  agents: PresentAgent[]
}

export interface AgentActivity {
  actor: string
  label: string
  tool: string
  slug: string | null
}

export interface ActivityFrame extends AgentActivity {
  channel: 'journal'
  type: 'activity'
  flow: string
  step: number
  phase: 'started' | 'ended'
}

export interface AgentClaim {
  actor: string
  label: string
  slug: string
  branch: string
  branch_id: string
  since: number
  last: number
}

export interface ClaimsFrame {
  channel: 'journal'
  type: 'claims'
  flow: string
  step: number
  claims: AgentClaim[]
  idle_after_s: number
}

export interface CaughtUpFrame {
  channel: 'journal'
  type: 'caught_up'
  flow: string
  step: number
  running: {
    run_id: string
    slug: string
    awaiting?: number
    experiment_id?: string
    store?: string
  }[]
  activity?: AgentActivity[]
  claims?: AgentClaim[]
  claim_idle_s?: number
  present_agents?: PresentAgent[]
}

export interface LaggedFrame {
  channel: 'journal'
  type: 'lagged'
}

export interface LogFrame {
  channel: 'logs'
  flow: string
  run_id: string
  seq: number
  stream: 'stdout' | 'stderr'
  text: string
}

export interface StreamErrorFrame {
  type: 'error'
  message: string
}

export type FilesFrame =
  | { channel: 'files'; type: 'changed'; directory: string; path: string }
  | { channel: 'files'; type: 'locks'; locks: WorkspaceFileLock[]; idle_after_s: number }
  | { channel: 'files'; type: 'lagged' }

export type StreamFrame =
  | FilesFrame
  | TransactionFrame
  | KernelFrame
  | StateFrame
  | AgentsFrame
  | PresenceFrame
  | ActivityFrame
  | ClaimsFrame
  | CaughtUpFrame
  | LaggedFrame
  | LogFrame
  | StreamErrorFrame
