import { api } from '@/api/client'
import { isAxiosError } from 'axios'
import { parse } from 'yaml'
import type {
  AgentHarness,
  ExperimentPublishOptions,
  PublishedAsset,
  PublishedExperiment,
  PublishTarget,
} from '@/flow/api/types'
import type {
  ArchiveInspection,
  FileRevision,
  AssetPage,
  AssetPreview,
  BranchTree,
  CancelledRun,
  CellContextPayload,
  CheckpointedBranch,
  CellDetail,
  CellLogs,
  CellsPage,
  CreatedFlow,
  DeletedCell,
  DeletedFlow,
  DuplicatedFlow,
  EditedCell,
  EndedAgentSession,
  ForkedBranch,
  FlowSettingsReport,
  JournalPage,
  NewCell,
  OpenedFlow,
  OpenFlowsListing,
  RanCell,
  RanLane,
  RenamedCell,
  RenamedFlow,
  RepairedFlow,
  RestartedKernel,
  RewoundBranch,
  SavedSettings,
  SwitchedBranch,
  WorkspaceFile,
  WorkspaceListing,
} from './workspace.interface'

const RPC_PATH = 'flow/rpc'
const TOKEN_HEADER = 'x-lumlflow-token'
const TOKEN_STORAGE_KEY = 'lumlflow.flow.token'
const UNAUTHORIZED = 401

interface RefusalDetails {
  flows?: { name: string; path: string; session_id: string }[]
  label?: string
  mtime_ns?: string
}

interface RpcError extends RefusalDetails {
  message: string
  kind?: string
}

interface RpcResponse<R> {
  result?: R
  error?: RpcError
}

export class WorkspaceUnauthorizedError extends Error {
  constructor() {
    super("this workspace's key is required. open the address `lumlflow ui` prints")
    this.name = 'WorkspaceUnauthorizedError'
  }
}

export class WorkspaceRefusedError extends Error {
  readonly kind: string | undefined

  constructor(
    message: string,
    kind?: string,
    readonly details: RefusalDetails = {},
  ) {
    super(message)
    this.name = 'WorkspaceRefusedError'
    this.kind = kind
  }
}

/** The file at the path was replaced since the version a request is bound to was opened. */
export class ArchiveChangedError extends Error {
  constructor() {
    super('This archive has changed since it was opened.')
    this.name = 'ArchiveChangedError'
  }
}

export class WorkspaceUnreachableError extends Error {
  constructor() {
    super('lumlflow daemon is not reachable')
    this.name = 'WorkspaceUnreachableError'
  }
}

/** The daemon's answer to a file request bound to a version the path no longer holds. */
export const ARCHIVE_CHANGED_STATUS = 409

function isArchiveChangedResponse(error: unknown): boolean {
  return (
    isAxiosError(error) &&
    error.response?.status === ARCHIVE_CHANGED_STATUS &&
    error.response.data?.error?.kind === 'ArchiveChanged'
  )
}

function getDaemonToken(): string | null {
  if (typeof window === 'undefined') return null
  return window.localStorage.getItem(TOKEN_STORAGE_KEY)
}

// Preserve exact integers in the manifest while keeping RPC sizes and row counts numeric.
function decodeInspection(text: string): RpcResponse<ArchiveInspection> {
  let needsExactIntegers = false
  const response: RpcResponse<ArchiveInspection> = JSON.parse(text, (_, value) => {
    if (typeof value === 'number' && Math.abs(value) > Number.MAX_SAFE_INTEGER) {
      needsExactIntegers = true
    }
    return value
  })
  if (needsExactIntegers && response.result?.manifest) {
    response.result.manifest = parse(text, { schema: 'json', intAsBigInt: true }).result.manifest
  }
  return response
}

async function call<P, R>(
  method: string,
  params: P,
  transformResponse?: (text: string) => RpcResponse<R>,
): Promise<R> {
  const token = getDaemonToken()
  if (!token) throw new WorkspaceUnauthorizedError()

  let response
  try {
    response = await api.post<RpcResponse<R>>(
      RPC_PATH,
      { method, params },
      {
        headers: { [TOKEN_HEADER]: token },
        validateStatus: () => true,
        ...(transformResponse && { transformResponse }),
      },
    )
  } catch {
    throw new WorkspaceUnreachableError()
  }

  if (response.status === UNAUTHORIZED) throw new WorkspaceUnauthorizedError()
  const refused = response.data.error
  if (refused) throw new WorkspaceRefusedError(refused.message, refused.kind, refused)
  if (response.status < 200 || response.status >= 300) {
    throw new Error(`lumlflow refused \`${method}\``)
  }
  return response.data.result as R
}

export const workspaceApi = {
  listFlows: (directory?: string, showHidden = false, offset = 0) =>
    call<Record<string, unknown>, WorkspaceListing>('workspace.list', {
      directory,
      show_hidden: showHidden,
      offset,
    }),

  /**
   * A signed URL of a file or archive member. With `version` (an inspection's), the URL and the
   * ticket are bound to that version of the file: once another file replaces it at the path,
   * both are refused with `ArchiveChangedError` instead of serving the new bytes.
   */
  async fileUrl(path: string, entry?: string, version?: string) {
    const token = getDaemonToken()
    if (!token) throw new WorkspaceUnauthorizedError()
    let data: { expires: number; signature: string }
    try {
      ;({ data } = await api.post<{ expires: number; signature: string }>('flow/file', null, {
        headers: { [TOKEN_HEADER]: token },
        params: { path, name: entry, v: version },
      }))
    } catch (error) {
      if (isArchiveChangedResponse(error)) throw new ArchiveChangedError()
      throw error
    }
    const params = new URLSearchParams({
      path,
      expires: String(data.expires),
      signature: data.signature,
    })
    if (entry !== undefined) params.set('name', entry)
    if (version !== undefined) params.set('v', version)
    const url = entry === undefined ? 'flow/file' : 'flow/file/entry'
    return `${api.getUri({ url })}?${params}`
  },

  inspectFile: (path: string) =>
    call<{ path: string }, ArchiveInspection>('file.inspect', { path }, decodeInspection),

  publishFile: (path: string, destination: PublishTarget) =>
    call<{ path: string } & PublishTarget, { job_id: string }>('file.publish', {
      path,
      ...destination,
    }),

  fileInfo: (path: string) =>
    call<{ path: string }, { file: WorkspaceFile | null }>('workspace.file', { path }),

  readText: (path: string) =>
    call<{ path: string }, FileRevision & { text: string; target?: string }>('file.read_text', {
      path,
    }),

  writeText: (path: string, text: string, mtime: string, revision: string, force = false) =>
    call<Record<string, unknown>, FileRevision>('file.write_text', {
      path,
      text,
      mtime_ns: mtime,
      revision,
      force,
    }),

  createFile: (directory: string, name: string) =>
    call<Record<string, string>, { path: string }>('file.create', { directory, name }),

  createFolder: (directory: string, name: string) =>
    call<Record<string, string>, { path: string }>('file.mkdir', { directory, name }),

  renameFile: (path: string, name: string, closeOpen: boolean | string[] = false) =>
    call<Record<string, unknown>, { path: string }>('file.rename', {
      path,
      name,
      close_open: closeOpen,
    }),

  moveFile: (path: string, destination: string, closeOpen: boolean | string[] = false) =>
    call<Record<string, unknown>, { path: string }>('file.move', {
      path,
      destination,
      close_open: closeOpen,
    }),

  deleteFile: (path: string, closeOpen: boolean | string[] = false) =>
    call<Record<string, unknown>, { path: string }>('file.delete', { path, close_open: closeOpen }),

  moveFlow: (flow: string, destination: string, closeOpen: boolean | string[] = false) =>
    call<Record<string, unknown>, { path: string }>('flow.move', {
      flow,
      destination,
      close_open: closeOpen,
    }),

  openFlows: (directory?: string) => {
    return call<{ directory?: string }, OpenFlowsListing>(
      'flows.open',
      directory ? { directory } : {},
    )
  },

  createFlow: (name: string, directory: string) =>
    call<{ name: string; directory: string }, CreatedFlow>('flow.init', { name, directory }),

  checkoutFlow: (flow: string, intent: string) =>
    call<{ flow: string; branch: string; intent: string }, unknown>('flow.checkout', {
      flow,
      branch: 'main',
      intent,
    }),

  renameFlow: (flow: string, name: string, closeOpen: boolean | string[] = false) =>
    call<Record<string, unknown>, RenamedFlow>('flow.rename', {
      flow,
      name,
      close_open: closeOpen,
    }),

  deleteFlow: (flow: string, closeOpen: boolean | string[] = false) =>
    call<Record<string, unknown>, DeletedFlow>('flow.delete', { flow, close_open: closeOpen }),

  duplicateFlow: (flow: string, name: string) =>
    call<{ flow: string; name: string }, DuplicatedFlow>('flow.duplicate', { flow, name }),

  tree: (flow?: string) => call<{ flow?: string }, BranchTree>('tree', flow ? { flow } : {}),

  switchBranch: (branch: string, intent: string, flow?: string) =>
    call<{ flow?: string; branch: string; intent: string }, SwitchedBranch>('switch', {
      ...(flow ? { flow } : {}),
      branch,
      intent,
    }),

  forkBranch: (name: string, from: string, flow?: string) =>
    call<
      { flow?: string; branch: string; name: string; from_branch: string; intent: string },
      ForkedBranch
    >('fork', {
      ...(flow ? { flow } : {}),
      branch: from,
      name,
      from_branch: from,
      intent: `started ${name} from ${from}`,
    }),

  rewindBranch: (branch: string, toStep: number, flow?: string) =>
    call<{ flow?: string; branch: string; to_step: number; intent: string }, RewoundBranch>(
      'rewind',
      {
        ...(flow ? { flow } : {}),
        branch,
        to_step: toStep,
        intent: `moved ${branch} to step ${toStep}`,
      },
    ),

  checkpointBranch: (branch: string, intent: string, flow?: string, step?: number) =>
    call<{ flow?: string; branch: string; intent: string; step?: number }, CheckpointedBranch>(
      'checkpoint',
      {
        ...(flow ? { flow } : {}),
        ...(step !== undefined ? { step } : {}),
        branch,
        intent,
      },
    ),

  cellsList: (flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string }, CellsPage>('cells.list', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
    }),

  assetPreview: (target: string, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; target: string }, AssetPreview>('asset.preview', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      target,
    }),

  // Rows of a table output past its preview, `limit` at a time from `offset`.
  assetPage: (target: string, offset: number, limit: number, flow?: string, branch?: string) =>
    call<
      {
        flow?: string
        branch?: string
        target: string
        query: { offset: number; limit: number }
      },
      AssetPage
    >('asset.page', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      target,
      query: { offset, limit },
    }),

  publishAsset: (target: string, destination: PublishTarget, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; target: string } & PublishTarget, PublishedAsset>(
      'asset.publish',
      {
        ...(flow ? { flow } : {}),
        ...(branch ? { branch } : {}),
        target,
        ...destination,
      },
    ),

  publishExperiment: (
    target: string,
    destination: PublishTarget,
    options: ExperimentPublishOptions,
    flow?: string,
    branch?: string,
  ) =>
    call<
      { flow?: string; branch?: string; target: string } & PublishTarget & ExperimentPublishOptions,
      PublishedExperiment
    >('experiment.publish', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      target,
      ...destination,
      ...options,
    }),

  journalSince: (flow?: string, cursor = 0) =>
    call<{ flow?: string; cursor: number }, JournalPage>('journal.since', {
      ...(flow ? { flow } : {}),
      cursor,
    }),

  renameCell: (slug: string, to: string, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; slug: string; to: string }, RenamedCell>('rename', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      slug,
      to,
    }),

  cellSource: (slug: string, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; slug: string }, CellDetail>('cells.show', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      slug,
    }),

  cellLogs: (slug: string, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; slug: string }, CellLogs>('cells.logs', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      slug,
    }),

  editCell: (
    slug: string,
    source: string,
    flow?: string,
    branch?: string,
    lock: { base?: string; force?: boolean } = {},
  ) =>
    call<
      {
        flow?: string
        branch?: string
        slug: string
        source: string
        base?: string
        force?: boolean
      },
      EditedCell
    >('cells.edit', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      slug,
      source,
      ...(lock.base ? { base: lock.base } : {}),
      ...(lock.force ? { force: true } : {}),
    }),

  editCells: (
    edits: { slug: string; source: string; base: string }[],
    flow?: string,
    branch?: string,
  ) =>
    call<
      { edits: typeof edits; flow?: string; branch?: string },
      { saved: EditedCell[]; error?: RpcError }
    >('cells.edit_many', { edits, flow, branch }),

  newCell: (params: {
    slug?: string
    source?: string
    after?: string
    flow?: string
    branch?: string
  }) =>
    call<
      {
        flow?: string
        branch?: string
        slug?: string
        source?: string
        after?: string
      },
      NewCell
    >('cells.new', {
      ...(params.flow ? { flow: params.flow } : {}),
      ...(params.branch ? { branch: params.branch } : {}),
      ...(params.slug ? { slug: params.slug } : {}),
      ...(params.source ? { source: params.source } : {}),
      ...(params.after ? { after: params.after } : {}),
    }),

  deleteCell: (slug: string, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; slug: string }, DeletedCell>('cells.delete', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      slug,
    }),

  endAgentSession: (actor: string, flow?: string) =>
    call<{ flow?: string; actor: string }, EndedAgentSession>('agent.end', {
      ...(flow ? { flow } : {}),
      actor,
    }),

  agentHarnesses: () =>
    call<Record<string, never>, { harnesses: AgentHarness[] }>('agents.harnesses', {}),

  setupAgentHarness: (harness: string, consent: boolean) =>
    call<{ harness: string; consent: boolean }, AgentHarness>('agents.setup', {
      harness,
      consent,
    }),

  removeAgentHarness: (harness: string) =>
    call<{ harness: string }, AgentHarness>('agents.remove', { harness }),

  agentPayload: (slug: string, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; slug: string }, CellContextPayload>('agent.payload', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      slug,
    }),

  runLane: (flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string }, RanLane>('run', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
    }),

  runCell: (target: string, flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string; target: string }, RanCell>('run', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
      target,
    }),

  cancelRun: (flow?: string, branch?: string) =>
    call<{ flow?: string; branch?: string }, CancelledRun>('cancel', {
      ...(flow ? { flow } : {}),
      ...(branch ? { branch } : {}),
    }),

  openFlow: (flow?: string) =>
    call<{ flow?: string }, OpenedFlow>('flow.open', {
      ...(flow ? { flow } : {}),
    }),

  repairFlow: (flow: string) => call<{ flow: string }, RepairedFlow>('flow.repair', { flow }),

  restartKernel: (flow?: string) =>
    call<{ flow?: string }, RestartedKernel>('kernel.restart', {
      ...(flow ? { flow } : {}),
    }),

  getSettings: (flow?: string) =>
    call<{ flow?: string }, SavedSettings>('settings.get', {
      ...(flow ? { flow } : {}),
    }),

  setSettings: (settings: Partial<FlowSettingsReport>, flow?: string) =>
    call<{ flow?: string } & Partial<FlowSettingsReport>, SavedSettings>('settings.set', {
      ...(flow ? { flow } : {}),
      ...settings,
    }),
}
