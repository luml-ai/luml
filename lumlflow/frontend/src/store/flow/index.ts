import type {
  AssetPreview,
  BranchRecord,
  CancelledRun,
  CellSummary,
  JournalTransaction,
  KernelState,
  RanLane,
} from '@/api/slices/workspace/workspace.interface'
import type {
  AgentSessionRecord,
  ExperimentPublishOptions,
  PresentAgent,
  PublishedAsset,
  PublishedExperiment,
  PublishTarget,
} from '@/flow/api/types'
import type { INotebookLane, INotebookLaneNode } from '@/components/notebooks/lanes/interface'
import { toCellName } from '@/components/notebooks/cell/cell.const'
import { buildEdges, layoutCells } from '@/components/notebooks/canvas.helpers'
import type {
  CanvasLayoutSize,
  CanvasPosition,
  NotebookAssetInterface,
  NotebookAssetType,
  NotebookHealthState,
  ViewMode,
} from '@/components/notebooks/notebooks.interface'
import { defineStore } from 'pinia'
import { computed, ref, shallowReactive } from 'vue'
import { useRouter } from 'vue-router'
import { useLocalStorage } from '@vueuse/core'
import { useToast } from 'primevue'
import { errorToast, successToast } from '@/toasts'
import { formatUpdatedAgo } from '@/helpers/date'
import { compareOrder } from './order'
import { WorkspaceRefusedError, workspaceApi } from '@/api/slices/workspace/workspace.api'
import { FlowStream, streamToken } from '@/api/streams/flow'
import type { AgentActivity, AgentClaim, StreamFrame } from '@/api/streams/flow'

export interface ExperimentUploadTarget {
  slug: string
  output: string
  experimentId: string
  /** The cell's `model` outputs, which go when the tracker links no models. */
  models: string[]
}

export interface CellEditContext {
  flow: string | undefined
  branch: string
  base: string
}

interface CellSource {
  source: string
  context: CellEditContext
}

interface CodeDraft extends CellSource {
  original: string
  conflicted: boolean
}

export interface LiveRun {
  run_id: string
  slug: string
  phase: 'queued' | 'running'
  experiment_id?: string
  store?: string
}

export type CellLiveState =
  | { kind: 'running'; run_id: string }
  | { kind: 'queued'; run_id: string }
  | {
      kind: 'agent'
      actor: string
      label: string
      tool: string | null
      inCall: boolean
      active: boolean
      color: string
    }

export const AGENT_COLORS = [
  'var(--p-blue-500)',
  'var(--p-orange-500)',
  'var(--p-purple-500)',
  'var(--p-teal-500)',
  'var(--p-pink-500)',
  'var(--p-green-500)',
]

export const DEFAULT_CLAIM_IDLE_MS = 180_000

export const AGENT_ACTIVE_MS = 30_000

const VIEW_MODE_QUERY_PARAM = 'view'

const VIEW_MODES_STORAGE_KEY = 'lumlflow:flow-view-modes'

const CANVAS_POSITIONS_STORAGE_KEY = 'lumlflow:flow-canvas-positions'

export interface PairedAgent {
  actor: string
  // What the user reads; `sessionLabel` is the label the agent registered.
  label: string
  sessionLabel: string
  color: string
  slug: string | null
  tool: string | null
}

// An agent connected where this notebook is, with no session on it yet: it is
// paired, and idle. Named as its harness is when the harness is known.
export interface PresentOnlyAgent {
  actor: string
  label: string
  sessionLabel: string
}

export function sessionName(session: AgentSessionRecord): string {
  return session.harness_name || session.label
}

function formatStepCount(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? '' : 's'}`
}

function toLane(
  record: BranchRecord,
  stepsByBranch: Map<string, JournalTransaction[]> | null,
): INotebookLane {
  return {
    id: record.branch,
    name: record.branch,
    stepsLabel: stepsByBranch
      ? formatStepCount(stepsByBranch.get(record.branch_id)?.length ?? 0, 'step')
      : null,
    updatedAgo: formatUpdatedAgo(record.last_intent?.ts ?? null),
    parentId: record.parent,
    state: record.archived ? 'inactive' : 'active',
    current: record.checked_out,
  }
}

const NOT_A_POSITION_OPS = new Set([
  'worktree_bound',
  'cell_noted',
  'flag_set',
  'agent_begin',
  'agent_end',
  'workspace_code_changed',
  'env_changed',
  'branch_archived',
  'checkpointed',
  'rewound',
  'cells_ordered',
])

function isPosition(transaction: JournalTransaction): boolean {
  if (transaction.actor === 'auto') return false
  if (!transaction.ops.length) return true
  return !transaction.ops.every((op) => NOT_A_POSITION_OPS.has(op.op))
}

function isPointMark(transaction: JournalTransaction): boolean {
  return transaction.ops.length > 0 && transaction.ops.every((op) => op.op === 'checkpointed')
}

function assetTypeFromKind(kind: string | undefined): NotebookAssetType {
  switch (kind) {
    case 'dataset':
      return 'dataset'
    case 'experiment':
      return 'experiment'
    case 'model':
      return 'model'
    case 'plot':
      return 'graph'
    default:
      return 'unknown'
  }
}

/** Whether the cell's last run stored its outputs: never-run and failed cells
 * declare outputs, a model among them, that hold no value to upload. */
export function hasStoredOutputs(cell: Pick<CellSummary, 'state'>): boolean {
  return cell.state === 'synced' || cell.state === 'unsynced'
}

function toNotebookCell(cell: CellSummary): NotebookAssetInterface {
  const kind = cell.primary ? cell.kinds[cell.primary] : undefined
  return {
    id: cell.slug,
    type: assetTypeFromKind(kind),
    produces: [...new Set(Object.values(cell.kinds).map(assetTypeFromKind))],
    name: cell.slug,
    unmaterialized: cell.state === 'unmaterialized',
    failed: cell.state === 'failed',
  }
}

function groupStepsByBranch(journal: JournalTransaction[]): Map<string, JournalTransaction[]> {
  const steps = new Map<string, JournalTransaction[]>()
  for (const transaction of journal) {
    if (!transaction.branch || !isPosition(transaction)) continue
    const branchSteps = steps.get(transaction.branch)
    if (branchSteps) branchSteps.push(transaction)
    else steps.set(transaction.branch, [transaction])
  }
  return steps
}

function buildLaneTree(
  records: BranchRecord[],
  stepsByBranch: Map<string, JournalTransaction[]> | null,
): INotebookLaneNode[] {
  const lanes = records.map((record) => toLane(record, stepsByBranch))
  const nodes = new Map<string, INotebookLaneNode>(
    lanes.map((lane) => [lane.id, { ...lane, children: [] }]),
  )
  const roots: INotebookLaneNode[] = []

  for (const lane of lanes) {
    const node = nodes.get(lane.id)
    if (!node) continue
    const parent = lane.parentId ? nodes.get(lane.parentId) : undefined
    if (parent) {
      parent.children.push(node)
    } else {
      roots.push(node)
    }
  }

  return roots
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isCanvasPosition(value: unknown): value is CanvasPosition {
  return (
    isPlainObject(value) &&
    typeof value.x === 'number' &&
    typeof value.y === 'number' &&
    Number.isFinite(value.x) &&
    Number.isFinite(value.y)
  )
}

type CanvasLayouts = Record<string, Record<string, Record<string, CanvasPosition>>>

function readCanvasLayouts(raw: unknown): CanvasLayouts {
  if (!isPlainObject(raw)) return {}
  const layouts: CanvasLayouts = {}
  for (const [flow, lanes] of Object.entries(raw)) {
    if (!isPlainObject(lanes)) continue
    for (const [lane, positions] of Object.entries(lanes)) {
      if (!isPlainObject(positions)) continue
      const valid: Record<string, CanvasPosition> = {}
      for (const [slug, position] of Object.entries(positions)) {
        if (isCanvasPosition(position)) valid[slug] = { x: position.x, y: position.y }
      }
      if (Object.keys(valid).length > 0) layouts[flow] = { ...layouts[flow], [lane]: valid }
    }
  }
  return layouts
}

function isViewMode(value: unknown): value is ViewMode {
  return value === 'canvas' || value === 'notebook'
}

export interface OpenFailure {
  kind: 'elsewhere' | 'journal' | 'missing'
  message: string
  repairable: boolean
}

function openFailureOf(error: unknown): OpenFailure | null {
  if (!(error instanceof WorkspaceRefusedError)) return null
  if (error.kind === 'FlowOpenElsewhere') {
    return { kind: 'elsewhere', message: error.message, repairable: false }
  }
  if (error.kind === 'FlowNotFound') {
    return { kind: 'missing', message: error.message, repairable: false }
  }
  if (error.kind === 'JournalCorruption') {
    const details = error.details as { repairable?: unknown }
    return { kind: 'journal', message: error.message, repairable: details.repairable === true }
  }
  return null
}

export const useFlowStore = defineStore('flow', () => {
  const toast = useToast()
  const router = useRouter()

  const isSidebarOpened = ref(true)

  const storedViewModes = useLocalStorage<Record<string, ViewMode>>(VIEW_MODES_STORAGE_KEY, {})
  const viewMode = computed<ViewMode>(() => {
    const fromUrl = router.currentRoute.value.query[VIEW_MODE_QUERY_PARAM]
    if (isViewMode(fromUrl)) return fromUrl
    const stored = currentFlow.value ? storedViewModes.value[currentFlow.value] : undefined
    return isViewMode(stored) ? stored : 'canvas'
  })

  const storedCanvasPositions = useLocalStorage<unknown>(CANVAS_POSITIONS_STORAGE_KEY, {})
  const canvasLayouts = computed<CanvasLayouts>(() =>
    readCanvasLayouts(storedCanvasPositions.value),
  )
  const canvasPositions = computed<Record<string, CanvasPosition>>(() =>
    lanePositions(currentFlow.value, cellsLane.value),
  )
  function lanePositions(flow: string | null, lane: string | null): Record<string, CanvasPosition> {
    if (!flow || !lane) return {}
    return { ...(canvasLayouts.value[flow]?.[lane] ?? {}) }
  }
  function writeLanePositions(
    flow: string,
    lane: string,
    positions: Record<string, CanvasPosition>,
  ) {
    const layouts = { ...canvasLayouts.value }
    const lanes = { ...(layouts[flow] ?? {}) }
    if (Object.keys(positions).length > 0) lanes[lane] = positions
    else delete lanes[lane]
    if (Object.keys(lanes).length > 0) layouts[flow] = lanes
    else delete layouts[flow]
    storedCanvasPositions.value = layouts
  }
  const heldCanvasPositions = ref<Record<string, CanvasPosition> | null>(null)
  // Manual sizes follow the lane like positions, but never leave memory.
  const sizesByLane = new Map<string, Map<string, CanvasLayoutSize>>()
  const canvasSizes = computed(() => {
    const key = JSON.stringify([currentFlow.value, cellsLane.value])
    let sizes = sizesByLane.get(key)
    if (!sizes) {
      sizes = shallowReactive(new Map<string, CanvasLayoutSize>())
      sizesByLane.set(key, sizes)
    }
    return sizes
  })
  const measuredCards = shallowReactive(new Map<string, CanvasLayoutSize>())
  const canvasEdges = computed(() => buildEdges(cells.value))
  const canvasLayout = computed(() =>
    layoutCells(
      cells.value,
      canvasEdges.value,
      heldCanvasPositions.value
        ? { ...heldCanvasPositions.value, ...canvasPositions.value }
        : canvasPositions.value,
      new Map([...measuredCards, ...canvasSizes.value]),
    ),
  )
  const hasCanvasLayout = computed(() =>
    cells.value.some(
      ({ slug }) =>
        Object.prototype.hasOwnProperty.call(canvasPositions.value, slug) ||
        canvasSizes.value.has(slug),
    ),
  )
  function updateCanvasPositions(
    change: (positions: Record<string, CanvasPosition>) => Record<string, CanvasPosition>,
  ) {
    const flow = currentFlow.value
    const lane = cellsLane.value
    if (!flow || !lane) return
    writeLanePositions(flow, lane, change(lanePositions(flow, lane)))
  }
  function saveCanvasPositions(positions: Record<string, CanvasPosition>) {
    updateCanvasPositions((current) => ({ ...current, ...positions }))
  }
  function pruneCanvasPositions(flow: string | null, lane: string | null, slugs: Set<string>) {
    if (!flow || !lane || slugs.size === 0) return
    for (const slug of canvasSizes.value.keys()) {
      if (!slugs.has(slug)) canvasSizes.value.delete(slug)
    }
    const positions = lanePositions(flow, lane)
    const kept = Object.fromEntries(Object.entries(positions).filter(([slug]) => slugs.has(slug)))
    if (Object.keys(kept).length === Object.keys(positions).length) return
    writeLanePositions(flow, lane, kept)
  }
  function copyCanvasPositions(from: string, to: string) {
    const flow = currentFlow.value
    if (!flow) return
    writeLanePositions(flow, to, lanePositions(flow, from))
  }
  function resetCanvasLayout() {
    if (!hasCanvasLayout.value) return
    canvasSizes.value.clear()
    updateCanvasPositions(() => ({}))
  }

  const reactivity = ref<'lazy' | 'auto'>('auto')
  const autoThresholdSeconds = ref(5)

  const branches = ref<BranchRecord[]>([])
  const currentFlow = ref<string | null>(null)
  // Why the notebook could not be opened: shown once, in place of the notebook.
  const openFailure = ref<OpenFailure | null>(null)
  const isRepairing = ref(false)
  const isBranchesLoading = ref(false)
  const isSwitchingBranch = ref(false)

  const cells = ref<CellSummary[]>([])
  const isCellsLoading = ref(false)
  const cellsLane = ref<string | null>(null)

  const kernelState = ref<KernelState | null>(null)
  const restartingFlow = ref<string | null>(null)
  const isKernelRestarting = computed(
    () => restartingFlow.value !== null && restartingFlow.value === currentFlow.value,
  )

  const journal = ref<JournalTransaction[]>([])
  const isJournalLoading = ref(false)
  const isJournalLoaded = ref(false)
  const stepsByBranch = computed(() =>
    isJournalLoaded.value ? groupStepsByBranch(journal.value) : null,
  )

  const isLaneForkPromptVisible = ref(false)

  const selectedCellId = ref<string | null>(null)
  const revealedCell = ref<{ id: string } | null>(null)
  const expandedCellId = ref<string | null>(null)
  const sources = shallowReactive(new Map<string, CellSource>())
  const drafts = ref(new Map<string, CodeDraft>())
  const hasUnsavedChanges = computed(() => drafts.value.size > 0)
  const savingCells = shallowReactive(new Set<string>())
  const runningCells = shallowReactive(new Set<string>())
  const forkFrom = ref<string>()
  let resolveFork: ((lane: string | null) => void) | undefined
  let editSession = 0

  const uploadExperimentTarget = ref<ExperimentUploadTarget | null>(null)
  const uploadModelTarget = ref<{ slug: string; output: string } | null>(null)
  const experimentRemovals = ref<Record<string, number>>({})
  const journalCatchUps = ref(0)

  const laneTree = computed(() => buildLaneTree(branches.value, stepsByBranch.value))
  const currentBranch = computed(() => branches.value.find((branch) => branch.checked_out) ?? null)
  const agentSessions = ref<AgentSessionRecord[]>([])
  const leasedSessions = computed(() =>
    currentBranch.value?.checked_out
      ? agentSessions.value
          .filter((session) => session.leased)
          .sort((left, right) => left.begun_step - right.begun_step)
      : [],
  )
  const presentAgents = ref<PresentAgent[]>([])
  // Connected agents with no leased session on this notebook. One leased here
  // is that session, so it is never listed twice; a leftover session nobody
  // holds does not hide the agent that is connected now.
  const presentOnlyAgents = computed<PresentOnlyAgent[]>(() => {
    if (!currentBranch.value?.checked_out) return []
    const registered = new Set(
      agentSessions.value.filter((session) => session.leased).map((session) => session.actor),
    )
    const seen = new Set<string>()
    const listed: PresentOnlyAgent[] = []
    for (const agent of presentAgents.value) {
      if (registered.has(agent.actor) || seen.has(agent.actor)) continue
      seen.add(agent.actor)
      listed.push({
        actor: agent.actor,
        label: agent.harness_name || agent.label,
        sessionLabel: agent.label,
      })
    }
    return listed
  })
  const pairedActors = computed(() => [
    ...leasedSessions.value.map((session) => session.actor),
    ...presentOnlyAgents.value.map((agent) => agent.actor),
  ])
  const pairedAgent = computed(() => leasedSessions.value[0] ?? null)
  const pairedAgentLabel = computed(
    () =>
      (pairedAgent.value ? sessionName(pairedAgent.value) : null) ??
      presentOnlyAgents.value[0]?.label ??
      null,
  )
  function agentColor(actor: string): string {
    const at = pairedActors.value.indexOf(actor)
    return AGENT_COLORS[Math.max(at, 0) % AGENT_COLORS.length] as string
  }
  const liveRuns = ref<LiveRun[]>([])
  const agentClaims = ref<AgentClaim[]>([])
  const claimIdleMs = ref(DEFAULT_CLAIM_IDLE_MS)
  const claimIdleMinutes = computed(() => claimIdleMs.value / 60_000)
  const agentCalls = ref<Record<string, AgentActivity>>({})
  // A claim lapses on its own, unannounced, and this is the clock the card
  // lets go by. It ticks only while there is a claim to lapse.
  const now = ref(Date.now())
  let claimClock: ReturnType<typeof setInterval> | null = null
  function keepClock() {
    const wanted = agentClaims.value.length > 0
    if (wanted && claimClock === null) {
      claimClock = setInterval(() => {
        now.value = Date.now()
      }, 5_000)
    } else if (!wanted && claimClock !== null) {
      clearInterval(claimClock)
      claimClock = null
    }
  }
  function setClaims(claims: AgentClaim[]) {
    agentClaims.value = claims
    now.value = Date.now()
    keepClock()
  }
  const liveClaims = computed(() => {
    const branchId = currentBranch.value?.branch_id
    return agentClaims.value.filter(
      (claim) => claim.branch_id === branchId && now.value - claim.last < claimIdleMs.value,
    )
  })
  function callOn(actor: string, slug: string | null): AgentActivity | null {
    const call = agentCalls.value[actor]
    if (!call) return null
    return slug === null || call.slug === null || call.slug === slug ? call : null
  }
  const pairedAgents = computed<PairedAgent[]>(() => [
    ...leasedSessions.value.map((session) => {
      const claim = liveClaims.value.find((held) => held.actor === session.actor)
      const slug = claim?.slug ?? null
      return {
        actor: session.actor,
        label: sessionName(session),
        sessionLabel: session.label,
        color: agentColor(session.actor),
        slug,
        tool: callOn(session.actor, slug)?.tool ?? null,
      }
    }),
    ...presentOnlyAgents.value.map((agent) => ({
      actor: agent.actor,
      label: agent.label,
      sessionLabel: agent.sessionLabel,
      color: agentColor(agent.actor),
      slug: null,
      tool: null,
    })),
  ])
  const cellLiveStates = computed<Record<string, CellLiveState>>(() => {
    const states: Record<string, CellLiveState> = {}
    for (const claim of liveClaims.value) {
      const call = agentCalls.value[claim.actor]
      const onThis = call !== undefined && call.slug === claim.slug
      states[claim.slug] = {
        kind: 'agent',
        actor: claim.actor,
        label: claim.label,
        tool: onThis ? call.tool : null,
        inCall: onThis,
        active: onThis || now.value - claim.last < AGENT_ACTIVE_MS,
        color: agentColor(claim.actor),
      }
    }
    for (const run of liveRuns.value) {
      const held = states[run.slug]
      if (run.phase === 'queued' && held?.kind === 'running') continue
      states[run.slug] = { kind: run.phase, run_id: run.run_id }
    }
    return states
  })
  const isAnythingRunning = computed(() => liveRuns.value.length > 0)
  const laneHealth = computed<NotebookHealthState | null>((previous) => {
    const lane = currentBranch.value?.branch
    if (!lane) return null
    if (isSwitchingBranch.value || cellsLane.value !== lane) return previous ?? null
    if (cells.value.length === 0) return 'empty'
    if (cells.value.some((cell) => cell.state === 'failed')) return 'failed'
    const slugs = new Set(cells.value.map((cell) => cell.slug))
    if (liveRuns.value.some((run) => run.phase === 'running' && slugs.has(run.slug))) {
      return 'running'
    }
    if (cells.value.some((cell) => cell.state === 'unsynced')) return 'unsynced'
    if (cells.value.some((cell) => cell.state === 'unmaterialized')) return 'unmaterialized'
    return 'synced'
  })
  const notebookCells = computed(() =>
    [...cells.value].sort((a, b) => compareOrder(a.order, b.order)).map(toNotebookCell),
  )
  const currentBranchActivities = computed(() => {
    const branchId = currentBranch.value?.branch_id
    if (!branchId) return []
    return journal.value
      .filter((transaction) => transaction.branch === branchId)
      .sort((a, b) => b.step - a.step)
  })

  const currentBranchSteps = computed(() => {
    const branchId = currentBranch.value?.branch_id
    const steps = branchId ? stepsByBranch.value?.get(branchId) : undefined
    return steps ? [...steps].sort((a, b) => b.step - a.step) : []
  })

  const currentBranchPoints = computed(() => {
    const points = new Map<number, string>()
    let lastPositionStep: number | undefined
    for (const transaction of [...currentBranchActivities.value].reverse()) {
      if (isPointMark(transaction)) {
        // Marks written before they folded name no step and ride the position before them.
        const step = transaction.ops[0]?.step ?? lastPositionStep
        if (step !== undefined) points.set(step, transaction.intent)
        continue
      }
      if (isPosition(transaction)) lastPositionStep = transaction.step
    }
    return points
  })

  const currentHeadStep = computed(() => {
    return currentBranch.value?.head_step ?? null
  })

  // After a rewind the lane stands behind its newest step; changing state there
  // would rewrite its history, so a change has to go on a new lane instead.
  const isBehindLaneHead = computed(() => {
    const branch = currentBranch.value
    return !!branch && branch.head_step < branch.newest_step
  })

  const currentBranchFamilyLine = computed(() => {
    const branch = currentBranch.value
    if (!branch || currentHeadStep.value === null) return ''
    if (branch.parent === null || branch.parent_step === null) return 'root lane'
    // Journal steps are numbered across the whole flow, so subtracting them
    // counts other lanes' steps too. Count this lane's own steps up to where it stands.
    const head = currentHeadStep.value
    const own = currentBranchSteps.value.filter((step) => step.step <= head).length
    return `started from ${branch.parent} · ${formatStepCount(own, 'step')} ago`
  })

  function ensureOnLaneHead(): boolean {
    if (!isBehindLaneHead.value) return true
    isLaneForkPromptVisible.value = true
    return false
  }

  function setLaneForkPromptVisible(visible: boolean) {
    isLaneForkPromptVisible.value = visible
    if (!visible) {
      resolveFork?.(null)
      resolveFork = undefined
      forkFrom.value = undefined
    }
  }

  function onLaneCreated(lane: string) {
    resolveFork?.(lane)
  }

  function toggleSidebar() {
    isSidebarOpened.value = !isSidebarOpened.value
  }

  function selectCell(id: string | null, { reveal = true }: { reveal?: boolean } = {}) {
    selectedCellId.value = id
    if (id && reveal) revealedCell.value = { id }
  }

  function clearRevealedCell() {
    revealedCell.value = null
  }

  function setExpandedCellId(id: string | null) {
    expandedCellId.value = id
  }

  function savedCellSource(slug: string) {
    const saved = sources.get(slug)
    if (saved?.context.flow !== (currentFlow.value ?? undefined)) return
    if (saved?.context.branch !== currentBranch.value?.branch) return
    return saved
  }

  function setDraft(slug: string, source: string) {
    const saved = savedCellSource(slug)
    const draft = drafts.value.get(slug)
    // Even undoing to the previous version is a new edit while a save is pending.
    if (source === (draft?.original ?? saved?.source) && !savingCells.has(slug)) {
      drafts.value.delete(slug)
    } else if (draft) {
      draft.source = source
    } else if (saved) {
      drafts.value.set(slug, {
        source,
        original: saved.source,
        context: saved.context,
        conflicted: false,
      })
    }
  }

  function discardDrafts() {
    editSession++
    drafts.value.clear()
    savingCells.clear()
    runningCells.clear()
    setLaneForkPromptVisible(false)
  }

  let discardConfirmation: Promise<boolean> | null = null

  function shareDiscardConfirmation(ask: () => Promise<boolean>): Promise<boolean> {
    discardConfirmation ??= ask().finally(() => {
      discardConfirmation = null
    })
    return discardConfirmation
  }

  function setUploadExperimentTarget(target: ExperimentUploadTarget | null) {
    uploadExperimentTarget.value = target
  }

  function setUploadModelTarget(target: { slug: string; output: string } | null) {
    uploadModelTarget.value = target
  }

  async function publishModel(destination: PublishTarget): Promise<PublishedAsset> {
    const target = uploadModelTarget.value
    if (!target) throw new Error('No model selected to promote')
    return workspaceApi.publishAsset(
      `${target.slug}.${target.output}`,
      destination,
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
  }

  async function publishExperiment(
    destination: PublishTarget,
    options: ExperimentPublishOptions,
  ): Promise<PublishedExperiment> {
    const target = uploadExperimentTarget.value
    if (!target) throw new Error('No experiment selected to promote')
    return workspaceApi.publishExperiment(
      `${target.slug}.${target.output}`,
      destination,
      options,
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
  }

  async function endAgentSession(actor: string) {
    await workspaceApi.endAgentSession(actor, currentFlow.value ?? undefined)
    await fetchBranches()
  }

  async function setViewMode(mode: ViewMode): Promise<boolean> {
    const flow = currentFlow.value
    const route = router.currentRoute.value
    const failure = await router.replace({
      query: { ...route.query, [VIEW_MODE_QUERY_PARAM]: mode },
    })
    if (failure) return false
    if (flow) storedViewModes.value = { ...storedViewModes.value, [flow]: mode }
    return true
  }

  function applySettings(settings: {
    reactivity: 'lazy' | 'auto'
    eager_cost_threshold_s: number
  }) {
    reactivity.value = settings.reactivity
    autoThresholdSeconds.value = settings.eager_cost_threshold_s
  }

  async function fetchSettings() {
    const flow = currentFlow.value
    try {
      const saved = await workspaceApi.getSettings(flow ?? undefined)
      applySettings(saved.settings)
    } catch (error) {
      if (failedToOpen(error, flow)) return
      toast.add(errorToast(error, 'Failed to load reactivity settings'))
    }
  }

  async function setReactivity(mode: 'lazy' | 'auto') {
    try {
      const saved = await workspaceApi.setSettings(
        { reactivity: mode },
        currentFlow.value ?? undefined,
      )
      applySettings(saved.settings)
    } catch (error) {
      toast.add(errorToast(error, 'Failed to update reactivity'))
    }
  }

  async function setAutoThresholdSeconds(seconds: number) {
    try {
      const saved = await workspaceApi.setSettings(
        { eager_cost_threshold_s: seconds },
        currentFlow.value ?? undefined,
      )
      applySettings(saved.settings)
    } catch (error) {
      toast.add(errorToast(error, 'Failed to update auto-run threshold'))
    }
  }

  let cascadeStream: FlowStream | null = null
  let stopCascadeFrame: (() => void) | null = null
  let cascadeSettleTimer: ReturnType<typeof setTimeout> | null = null

  function scheduleLiveRefetch() {
    if (cascadeSettleTimer !== null) clearTimeout(cascadeSettleTimer)
    cascadeSettleTimer = setTimeout(() => {
      cascadeSettleTimer = null
      void fetchBranches()
    }, 250)
  }

  function disconnectCascadeStream() {
    setClaims([])
    agentCalls.value = {}
    stopCascadeFrame?.()
    stopCascadeFrame = null
    cascadeStream?.close()
    cascadeStream = null
    if (cascadeSettleTimer !== null) {
      clearTimeout(cascadeSettleTimer)
      cascadeSettleTimer = null
    }
  }

  async function connectCascadeStream(flow: string) {
    disconnectCascadeStream()
    const token = streamToken()
    if (!token) return
    try {
      const opened = await workspaceApi.openFlow(flow)
      // A later setFlow owns the stream now. Nothing below awaits, so an
      // older open stops here before it can create one.
      if (currentFlow.value !== flow) return
      // A→B→A puts two opens of A in flight; the second replaces the first.
      disconnectCascadeStream()
      if (opened.kernel) kernelState.value = opened.kernel.state
      const stream = new FlowStream({ token })
      cascadeStream = stream
      stopCascadeFrame = stream.onFrame((frame: StreamFrame) => {
        if (!('channel' in frame) || frame.channel !== 'journal') return
        if (frame.type === 'lagged' || frame.flow !== opened.path) return
        receiveLiveFrame(frame)
      })
      stream.connect()
      stream.watchJournal(opened.path, opened.flow_id)
    } catch (error) {
      if (failedToOpen(error, flow)) return
      toast.add(errorToast(error, 'Failed to open a live connection for cell updates'))
    }
  }

  function receiveLiveFrame(frame: StreamFrame) {
    if (!('channel' in frame) || frame.channel !== 'journal') return
    if (frame.type === 'lagged') return
    if (frame.type === 'state') {
      receiveStateFrame(frame)
      return
    }
    if (frame.type === 'agents') {
      // The whole list at that moment, lease state included — replace it.
      // Nothing else in the tree moved, so no refetch is owed for it. An
      // agent whose lease is gone holds nothing and is in no call; the
      // daemon's own claims frame follows, this only gets there first.
      agentSessions.value = frame.sessions
      const leased = new Set(
        frame.sessions.filter((session) => session.leased).map((session) => session.actor),
      )
      setClaims(agentClaims.value.filter((claim) => leased.has(claim.actor)))
      agentCalls.value = Object.fromEntries(
        Object.entries(agentCalls.value).filter(([actor]) => leased.has(actor)),
      )
      return
    }
    if (frame.type === 'presence') {
      presentAgents.value = frame.agents
      return
    }
    if (frame.type === 'claims') {
      claimIdleMs.value = frame.idle_after_s * 1000
      setClaims(frame.claims)
      return
    }
    if (frame.type === 'activity') {
      const calls = { ...agentCalls.value }
      if (frame.phase === 'started') {
        calls[frame.actor] = {
          actor: frame.actor,
          label: frame.label,
          tool: frame.tool,
          slug: frame.slug,
        }
      } else {
        delete calls[frame.actor]
      }
      agentCalls.value = calls
      return
    }
    if (frame.type === 'caught_up') {
      // State frames such as experiment_removed aren't replayed on reconnect.
      journalCatchUps.value++
      liveRuns.value = frame.running.map((entry) => ({
        run_id: entry.run_id,
        slug: entry.slug,
        experiment_id: entry.experiment_id,
        store: entry.store,
        phase: 'running',
      }))
      if (frame.claim_idle_s) claimIdleMs.value = frame.claim_idle_s * 1000
      if (frame.present_agents) presentAgents.value = frame.present_agents
      setClaims(frame.claims ?? [])
      agentCalls.value = Object.fromEntries(
        (frame.activity ?? []).map((entry) => [entry.actor, entry]),
      )
      scheduleLiveRefetch()
      return
    }
    if (frame.type === 'kernel') {
      receiveKernelFrame(frame)
      scheduleLiveRefetch()
      return
    }
    if (frame.type === 'transaction' && rewindsCurrentLane(frame.transaction.ops)) {
      leaveMovedLane()
    }
    scheduleLiveRefetch()
  }

  function receiveStateFrame(frame: Extract<StreamFrame, { type: 'state' }>) {
    if (frame.state === 'order_changed') {
      scheduleLiveRefetch()
      return
    }
    if (frame.state !== 'experiment_removed') return
    if (!frame.lane || frame.lane !== currentBranch.value?.branch) return
    if (frame.cell) {
      experimentRemovals.value = {
        ...experimentRemovals.value,
        [frame.cell]: (experimentRemovals.value[frame.cell] ?? 0) + 1,
      }
    }
    scheduleLiveRefetch()
  }

  function rewindsCurrentLane(ops: unknown[]): boolean {
    const branchId = currentBranch.value?.branch_id
    if (!branchId) return false
    return ops.some((op) => {
      const held = op as { op?: string; branch_id?: string }
      return held.op === 'rewound' && held.branch_id === branchId
    })
  }

  function leaveMovedLane() {
    const branchId = currentBranch.value?.branch_id
    setClaims(agentClaims.value.filter((claim) => claim.branch_id !== branchId))
    agentCalls.value = {}
  }

  function receiveKernelFrame(frame: Extract<StreamFrame, { type: 'kernel' }>) {
    if (frame.event === 'kernel_state') {
      if (frame.kernel) kernelState.value = frame.kernel
      // A kernel that died mid-run reports no ending for it.
      if (frame.kernel === 'stopped') liveRuns.value = []
      return
    }
    if (!frame.run_id) return
    const runId = frame.run_id
    const others = liveRuns.value.filter((entry) => entry.run_id !== runId)
    if (frame.event === 'awaiting') {
      const held = liveRuns.value.find((entry) => entry.run_id === runId)
      if (frame.awaiting === 0) {
        liveRuns.value = others
      } else if (!held) {
        liveRuns.value = [...others, { run_id: runId, slug: frame.slug ?? '', phase: 'queued' }]
      }
      return
    }
    if (frame.event === 'experiment_started') {
      const run = liveRuns.value.find((entry) => entry.run_id === runId)
      if (run) {
        run.experiment_id = frame.experiment_id
        run.store = frame.store
      }
      return
    }
    if (frame.event === 'started') {
      liveRuns.value = [...others, { run_id: runId, slug: frame.slug ?? '', phase: 'running' }]
      return
    }
    if (frame.event === 'materialized' || frame.event === 'failed') {
      liveRuns.value = others
    }
  }

  async function restartKernel() {
    const flow = currentFlow.value
    if (flow === null) return
    restartingFlow.value = flow
    try {
      const restarted = await workspaceApi.restartKernel(flow)
      if (currentFlow.value === flow) kernelState.value = restarted.kernel.state
    } finally {
      if (restartingFlow.value === flow) restartingFlow.value = null
    }
  }

  function setFlow(flow: string | null) {
    if (currentFlow.value === flow) return
    discardDrafts()
    sources.clear()
    currentFlow.value = flow
    kernelState.value = null
    restartingFlow.value = null
    loadFlow()
  }

  function loadFlow() {
    const flow = currentFlow.value
    openFailure.value = null
    void fetchBranches()
    void fetchSettings()
    if (flow) {
      void connectCascadeStream(flow)
    } else {
      disconnectCascadeStream()
    }
  }

  /**
   * True when `error` says the notebook cannot be opened at all: it is shown once, not toasted.
   * `flow` is the notebook the request was for; a refusal that arrives after the user moved on
   * to another notebook is not shown on that one.
   */
  function failedToOpen(error: unknown, flow: string | null) {
    const failure = openFailureOf(error)
    if (!failure) return false
    if (currentFlow.value === flow) openFailure.value = failure
    return true
  }

  async function repairFlow() {
    const flow = currentFlow.value
    if (!flow || isRepairing.value) return
    isRepairing.value = true
    try {
      const repaired = await workspaceApi.repairFlow(flow)
      if (repaired.repaired && (repaired.lost_lanes?.length || repaired.lost_unknown)) {
        toast.add({
          severity: 'warn',
          summary: 'Notebook repaired, some lane changes are only in the backup',
          detail: repaired.message,
          life: 30000,
        })
      } else if (repaired.repaired) {
        toast.add(successToast(repaired.message, 'Notebook repaired', 15000))
      }
      if (currentFlow.value === flow) loadFlow()
    } catch (error) {
      toast.add(errorToast(error, 'Failed to repair the notebook'))
    } finally {
      isRepairing.value = false
    }
  }

  async function fetchBranches() {
    const flow = currentFlow.value
    isBranchesLoading.value = true
    try {
      const tree = await workspaceApi.tree(flow ?? undefined)
      branches.value = tree.branches
      agentSessions.value = tree.agent_sessions ?? []
      presentAgents.value = tree.present_agents ?? []
    } catch (error) {
      if (failedToOpen(error, flow)) return
      toast.add(errorToast(error, 'Failed to load branches'))
    } finally {
      isBranchesLoading.value = false
    }
    await Promise.all([fetchCells(), fetchJournal()])
  }

  let cellsRequest = 0
  async function fetchCells() {
    const request = ++cellsRequest
    isCellsLoading.value = true
    const flow = currentFlow.value
    const lane = currentBranch.value?.branch ?? null
    try {
      const page = await workspaceApi.cellsList(flow ?? undefined, lane ?? undefined)
      if (request !== cellsRequest) return
      cells.value = page.cells
      if (selectedCellId.value && !page.cells.some((cell) => cell.slug === selectedCellId.value)) {
        selectCell(null)
      }
      cellsLane.value = lane
      pruneCanvasPositions(flow, lane, new Set(page.cells.map((cell) => cell.slug)))
    } catch (error) {
      if (request === cellsRequest && !failedToOpen(error, flow)) {
        toast.add(errorToast(error, 'Failed to load cells'))
      }
    } finally {
      if (request === cellsRequest) isCellsLoading.value = false
    }
  }

  async function fetchJournal() {
    const flow = currentFlow.value
    isJournalLoading.value = true
    try {
      const page = await workspaceApi.journalSince(flow ?? undefined)
      journal.value = page.transactions
      isJournalLoaded.value = true
    } catch (error) {
      isJournalLoaded.value = false
      if (failedToOpen(error, flow)) return
      toast.add(errorToast(error, 'Failed to load activities'))
    } finally {
      isJournalLoading.value = false
    }
  }

  async function switchBranch(branch: string) {
    if (isSwitchingBranch.value || currentBranch.value?.branch === branch) return
    isSwitchingBranch.value = true
    try {
      await workspaceApi.switchBranch(
        branch,
        `put ${branch} on disk`,
        currentFlow.value ?? undefined,
      )
      await fetchBranches()
    } catch (error) {
      toast.add(errorToast(error, 'Failed to switch branch'))
    } finally {
      isSwitchingBranch.value = false
    }
  }

  async function renameCell(slug: string, to: string) {
    const shown = Object.fromEntries(canvasLayout.value)
    const position = shown[slug]
    const pinned = canvasPositions.value[slug]
    const size = canvasSizes.value.get(slug)
    heldCanvasPositions.value = position ? { ...shown, [to]: position } : shown
    try {
      const renamed = await workspaceApi.renameCell(
        slug,
        to,
        currentFlow.value ?? undefined,
        currentBranch.value?.branch,
      )
      if (selectedCellId.value === slug) selectedCellId.value = renamed.slug
      if (size) {
        canvasSizes.value.delete(slug)
        canvasSizes.value.set(renamed.slug, size)
      }
      const draft = drafts.value.get(slug)
      if (draft) {
        drafts.value.delete(slug)
        drafts.value.set(renamed.slug, draft)
      }
      sources.delete(slug)
      updateCanvasPositions((current) => {
        delete current[slug]
        delete current[renamed.renamed_from]
        if (pinned) current[renamed.slug] = pinned
        return current
      })
      if (position && renamed.slug !== to) {
        heldCanvasPositions.value = { ...heldCanvasPositions.value, [renamed.slug]: position }
      }
      await fetchCells()
    } finally {
      heldCanvasPositions.value = null
    }
  }

  async function fetchCellSource(
    slug: string,
  ): Promise<{ source: string; context: CellEditContext }> {
    const flow = currentFlow.value ?? undefined
    const detail = await workspaceApi.cellSource(slug, flow, currentBranch.value?.branch)
    return {
      source: detail.source,
      context: { flow, branch: detail.branch, base: detail.definition_hash },
    }
  }

  async function fetchAssetPage(slug: string, output: string, offset: number, limit: number) {
    return workspaceApi.assetPage(
      `${slug}.${output}`,
      offset,
      limit,
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
  }

  // A note cell's prose, as the daemon dedents it from the class docstring.
  async function fetchCellNote(slug: string): Promise<string> {
    const detail = await workspaceApi.cellSource(
      slug,
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
    return detail.doc ?? ''
  }

  async function fetchAssetPreview(slug: string, output?: string): Promise<AssetPreview> {
    const target = output ? `${slug}.${output}` : slug
    return workspaceApi.assetPreview(
      target,
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
  }

  async function fetchCellLogs(slug: string): Promise<string | null> {
    const detail = await workspaceApi.cellLogs(
      slug,
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
    return detail.logs
  }

  async function copyCellContext(slug: string): Promise<string> {
    const payload = await workspaceApi.agentPayload(
      slug,
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
    return payload.text
  }

  async function copyCellCode(slug: string) {
    try {
      const code = drafts.value.get(slug) ?? savedCellSource(slug) ?? (await fetchCellSource(slug))
      await navigator.clipboard.writeText(code.source)
      toast.add(successToast('Code copied to clipboard'))
    } catch (error) {
      toast.add(errorToast(error, 'Failed to copy code'))
    }
  }

  async function isLaneBehindHead(branch: string, flow?: string): Promise<boolean> {
    const tree = await workspaceApi.tree(flow)
    if (flow === (currentFlow.value ?? undefined)) branches.value = tree.branches
    const lane = tree.branches.find((record) => record.branch === branch)
    return !!lane && lane.head_step < lane.newest_step
  }

  function nextDuplicateSlug(slug: string): string {
    const taken = new Set(cells.value.map((cell) => cell.slug.toLowerCase()))
    const base = toCellName(slug)
    let candidate = `${base}_copy`
    let suffix = 2
    while (taken.has(candidate.toLowerCase())) {
      candidate = `${base}_copy_${suffix}`
      suffix += 1
    }
    return candidate
  }

  async function duplicateCell(slug: string): Promise<string> {
    const flow = currentFlow.value ?? undefined
    const branch = currentBranch.value?.branch
    const detail = await workspaceApi.cellSource(slug, flow, branch)
    const created = await workspaceApi.newCell({
      slug: nextDuplicateSlug(slug),
      source: detail.source,
      after: slug,
      flow,
      branch,
    })
    await fetchCells()
    return created.slug
  }

  async function addCellDownstream(slug: string): Promise<string> {
    const created = await workspaceApi.newCell({
      after: slug,
      flow: currentFlow.value ?? undefined,
      branch: currentBranch.value?.branch,
    })
    await fetchCells()
    return created.slug
  }

  async function createCell(name: string): Promise<string> {
    const created = await workspaceApi.newCell({
      slug: name,
      flow: currentFlow.value ?? undefined,
      branch: currentBranch.value?.branch,
    })
    await fetchCells()
    return created.slug
  }

  async function deleteCell(slug: string) {
    await workspaceApi.deleteCell(slug, currentFlow.value ?? undefined, currentBranch.value?.branch)
    drafts.value.delete(slug)
    canvasSizes.value.delete(slug)
    sources.delete(slug)
    if (selectedCellId.value === slug) selectedCellId.value = null
    if (expandedCellId.value === slug) expandedCellId.value = null
    await fetchCells()
  }

  async function createLane(
    name: string,
    options: { switchTo?: boolean; from?: string } = {},
  ): Promise<string> {
    const from = options.from ?? currentBranch.value?.branch
    if (!from) throw new Error('No branch to fork from')
    const forked = await workspaceApi.forkBranch(name, from, currentFlow.value ?? undefined)
    copyCanvasPositions(from, forked.branch)
    if (options.switchTo) {
      await switchBranch(forked.branch)
      if (currentBranch.value?.branch !== forked.branch) {
        throw new Error('Could not switch to the new lane')
      }
      for (const draft of drafts.value.values()) {
        if (draft.context.branch === from)
          draft.context = { ...draft.context, branch: forked.branch }
      }
    } else {
      await fetchBranches()
    }
    return forked.branch
  }

  async function rewindBranch(step: number) {
    const branch = currentBranch.value?.branch
    if (!branch) throw new Error('No branch to rewind')
    await workspaceApi.rewindBranch(branch, step, currentFlow.value ?? undefined)
    leaveMovedLane()
    await fetchBranches()
  }

  async function createPoint(name: string, step?: number) {
    const branch = currentBranch.value?.branch
    if (!branch) throw new Error('No branch to mark')
    await workspaceApi.checkpointBranch(branch, name, currentFlow.value ?? undefined, step)
    await fetchJournal()
  }

  // Snapshot before the first await. The editor stays writable until execution starts.
  async function prepareRun(slugs: string[], force = false) {
    const session = editSession
    const edits = slugs.flatMap((slug) => {
      const draft = drafts.value.get(slug)
      return draft ? [{ slug, draft, source: draft.source }] : []
    })
    const flow = currentFlow.value ?? undefined
    let branch = edits[0]?.draft.context.branch ?? currentBranch.value?.branch
    if (
      edits.some(
        ({ slug, draft }) =>
          draft.context.branch !== branch ||
          draft.context.flow !== flow ||
          savingCells.has(slug) ||
          runningCells.has(slug) ||
          cellLiveStates.value[slug],
      )
    ) {
      toast.add(
        errorToast(new Error('A draft is busy or belongs to another lane'), 'Could not save code'),
      )
      return null
    }
    for (const { slug } of edits) savingCells.add(slug)
    try {
      const behind =
        branch && hasUnsavedChanges.value
          ? await isLaneBehindHead(branch, flow)
          : isBehindLaneHead.value
      if (session !== editSession) return null
      if (behind) {
        if (isLaneForkPromptVisible.value) return null
        forkFrom.value = branch
        isLaneForkPromptVisible.value = true
        const lane = await new Promise<string | null>((resolve) => {
          resolveFork = resolve
        })
        if (!lane || session !== editSession) return null
        branch = lane
      }
      for (const { slug, draft } of edits) {
        if (drafts.value.get(slug) !== draft || cellLiveStates.value[slug]) return null
        if (branch) draft.context = { ...draft.context, branch }
      }
      const batch =
        edits.length > 1
          ? await workspaceApi.editCells(
              edits.map(({ slug, source, draft }) => ({ slug, source, base: draft.context.base })),
              flow,
              branch,
            )
          : null
      for (const [index, { slug, draft, source }] of edits.entries()) {
        let saved
        try {
          if (batch) {
            saved = batch.saved[index]
            if (!saved) {
              throw new WorkspaceRefusedError(
                batch.error?.message ?? 'Save failed',
                batch.error?.kind,
              )
            }
          } else {
            saved = await workspaceApi.editCell(slug, source, flow, branch, {
              base: draft.context.base,
              force: force || undefined,
            })
          }
        } catch (error) {
          if (error instanceof WorkspaceRefusedError && error.kind === 'EditConflict') {
            draft.conflicted = true
            return null
          }
          throw error
        }
        if (session !== editSession || drafts.value.get(slug) !== draft) return null
        const context = { ...draft.context, base: saved.definition_hash }
        if (currentBranch.value?.branch === branch) sources.set(slug, { source, context })
        if (draft.source === source) drafts.value.delete(slug)
        else Object.assign(draft, { original: source, context, conflicted: false })
      }
      return { flow, branch }
    } catch (error) {
      toast.add(errorToast(error, 'Failed to save code'))
      return null
    } finally {
      if (session === editSession) {
        for (const { slug, draft } of edits) {
          savingCells.delete(slug)
          if (drafts.value.get(slug) === draft && draft.source === draft.original) {
            drafts.value.delete(slug)
          }
        }
      }
    }
  }

  async function runLane(saveDrafts = false): Promise<RanLane | null> {
    const session = editSession
    const target = await prepareRun(saveDrafts ? [...drafts.value.keys()] : [])
    if (!target || session !== editSession) return null
    try {
      return await workspaceApi.runLane(target.flow, target.branch)
    } finally {
      await fetchBranches()
    }
  }

  async function stopSession(): Promise<CancelledRun> {
    const result = await workspaceApi.cancelRun(
      currentFlow.value ?? undefined,
      currentBranch.value?.branch,
    )
    await fetchBranches()
    return result
  }

  async function runCell(slug: string, force = false) {
    if (runningCells.has(slug) || savingCells.has(slug) || cellLiveStates.value[slug]) return
    const session = editSession
    const target = await prepareRun([slug], force)
    if (!target || session !== editSession) return
    runningCells.add(slug)
    try {
      const result = await workspaceApi.runCell(slug, target.flow, target.branch)
      if (result.failed) {
        toast.add(errorToast(new Error(`\`${result.failed}\` failed to run`), 'Run failed'))
      } else {
        toast.add(successToast(`\`${slug}\` is up to date`))
      }
    } catch (error) {
      toast.add(errorToast(error, 'Failed to run cell'))
    } finally {
      if (session === editSession) {
        runningCells.delete(slug)
        await fetchCells()
      }
    }
  }

  function reset() {
    discardDrafts()
    sources.clear()
    disconnectCascadeStream()
    isSidebarOpened.value = true
    reactivity.value = 'auto'
    autoThresholdSeconds.value = 5
    branches.value = []
    agentSessions.value = []
    presentAgents.value = []
    liveRuns.value = []
    setClaims([])
    agentCalls.value = {}
    currentFlow.value = null
    openFailure.value = null
    isRepairing.value = false
    isBranchesLoading.value = false
    isSwitchingBranch.value = false
    isLaneForkPromptVisible.value = false
    cells.value = []
    cellsLane.value = null
    sizesByLane.clear()
    measuredCards.clear()
    isCellsLoading.value = false
    kernelState.value = null
    restartingFlow.value = null
    journal.value = []
    isJournalLoading.value = false
    isJournalLoaded.value = false
    selectedCellId.value = null
    revealedCell.value = null
    expandedCellId.value = null
    uploadExperimentTarget.value = null
    uploadModelTarget.value = null
    experimentRemovals.value = {}
  }

  return {
    isSidebarOpened,
    toggleSidebar,
    viewMode,
    setViewMode,
    canvasPositions,
    canvasSizes,
    measuredCards,
    canvasEdges,
    canvasLayout,
    hasCanvasLayout,
    saveCanvasPositions,
    resetCanvasLayout,
    reactivity,
    setReactivity,
    autoThresholdSeconds,
    setAutoThresholdSeconds,
    fetchSettings,
    branches,
    currentFlow,
    setFlow,
    openFailure,
    isRepairing,
    repairFlow,
    retryOpen: loadFlow,
    laneTree,
    currentBranch,
    currentBranchFamilyLine,
    currentHeadStep,
    currentBranchSteps,
    isBehindLaneHead,
    isLaneForkPromptVisible,
    ensureOnLaneHead,
    setLaneForkPromptVisible,
    currentBranchPoints,
    isBranchesLoading,
    isSwitchingBranch,
    fetchBranches,
    switchBranch,
    createLane,
    rewindBranch,
    createPoint,
    runLane,
    stopSession,
    reset,
    cells,
    notebookCells,
    isCellsLoading,
    fetchCells,
    kernelState,
    isKernelRestarting,
    restartKernel,
    renameCell,
    fetchCellSource,
    fetchCellNote,
    fetchAssetPage,
    fetchCellLogs,
    copyCellContext,
    fetchAssetPreview,
    copyCellCode,
    onLaneCreated,
    forkFrom,
    duplicateCell,
    addCellDownstream,
    createCell,
    deleteCell,
    runCell,
    journal,
    currentBranchActivities,
    isJournalLoading,
    fetchJournal,
    selectedCellId,
    revealedCell,
    selectCell,
    clearRevealedCell,
    expandedCellId,
    setExpandedCellId,
    hasUnsavedChanges,
    sources,
    savedCellSource,
    drafts,
    setDraft,
    savingCells,
    runningCells,
    discardDrafts,
    shareDiscardConfirmation,
    uploadExperimentTarget,
    setUploadExperimentTarget,
    publishExperiment,
    uploadModelTarget,
    setUploadModelTarget,
    publishModel,
    agentSessions,
    presentAgents,
    presentOnlyAgents,
    pairedAgent,
    pairedAgentLabel,
    endAgentSession,
    liveRuns,
    laneHealth,
    agentClaims,
    claimIdleMinutes,
    pairedAgents,
    cellLiveStates,
    isAnythingRunning,
    receiveLiveFrame,
    experimentRemovals,
    journalCatchUps,
  }
})
