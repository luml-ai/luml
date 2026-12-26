import type {
  AssetTracker,
  CellSummary,
  PreviewBlock,
} from '@/api/slices/workspace/workspace.interface'
import type { CellTab } from '@/components/notebooks/cell/cell.interface'
import { CodeXml, NotebookText, Scroll } from '@lucide/vue'
import { computed, ref, toValue, watch, type MaybeRefOrGetter } from 'vue'
import { useFlowStore } from '@/store/flow'
import { capitalize } from '@/helpers/string'
import {
  CELL_OUTPUT_KIND_ICONS,
  DEFAULT_OUTPUT_KIND_ICON,
} from '@/components/notebooks/cell/cell.const'

export const NOTE_TAB_ID = 'note'
export const CODE_TAB_ID = 'code'
export const LOGS_TAB_ID = 'logs'
const OUTPUT_TAB_PREFIX = 'output:'

export type CellTabContent =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; blocks: PreviewBlock[]; truncated: boolean; tracker?: AssetTracker | null }

function outputTabId(name: string): string {
  return `${OUTPUT_TAB_PREFIX}${name}`
}

function outputNameFromTabId(id: string): string {
  return id.slice(OUTPUT_TAB_PREFIX.length)
}

/** The output a tab shows, or undefined for the note, code and logs tabs. */
export function outputOfTab(id: string): string | undefined {
  return id.startsWith(OUTPUT_TAB_PREFIX) ? outputNameFromTabId(id) : undefined
}

export function useCellTabs(cell: MaybeRefOrGetter<CellSummary>) {
  const flowStore = useFlowStore()

  const tabs = computed<CellTab[]>(() => {
    const summary = toValue(cell)
    const outputs = Object.entries(summary.kinds).map(([name, kind]) => ({
      id: outputTabId(name),
      label: capitalize(name),
      icon: CELL_OUTPUT_KIND_ICONS[kind] ?? DEFAULT_OUTPUT_KIND_ICON,
    }))
    return [
      ...(summary.note ? [{ id: NOTE_TAB_ID, label: 'Note', icon: NotebookText }] : []),
      ...outputs,
      { id: CODE_TAB_ID, label: 'Code', icon: CodeXml },
      { id: LOGS_TAB_ID, label: 'Logs', icon: Scroll },
    ]
  })

  const activeTab = ref<string>(tabs.value[0]?.id ?? CODE_TAB_ID)

  const cellSnapshot = computed(() => JSON.stringify(toValue(cell)))

  const cache = new Map<string, CellTabContent>()
  const freshAt = new Map<string, string>()
  const content = ref<CellTabContent>({ status: 'idle' })

  async function loadOutput(tabId: string) {
    const snapshot = cellSnapshot.value
    const cached = cache.get(tabId)
    if (cached && freshAt.get(tabId) === snapshot) {
      content.value = cached
      return
    }

    if (toValue(cell).state === 'unmaterialized') {
      const value: CellTabContent = {
        status: 'error',
        message: 'This output has not produced a value yet',
      }
      cache.set(tabId, value)
      freshAt.set(tabId, snapshot)
      content.value = value
      return
    }

    content.value = cached ?? { status: 'loading' }
    try {
      const asset = await flowStore.fetchAssetPreview(
        toValue(cell).slug,
        outputNameFromTabId(tabId),
      )
      const loaded: CellTabContent = asset.preview
        ? {
            status: 'ready',
            tracker: asset.tracker,
            blocks: asset.preview.blocks,
            truncated: asset.preview.truncated,
          }
        : { status: 'error', message: 'This output has not produced a value yet' }
      cache.set(tabId, loaded)
      freshAt.set(tabId, snapshot)
      if (activeTab.value === tabId) content.value = loaded
    } catch (error) {
      if (!cached && activeTab.value === tabId) {
        content.value = {
          status: 'error',
          message: error instanceof Error ? error.message : 'Failed to load preview',
        }
      }
    }
  }

  watch(tabs, (list) => {
    if (!list.some((tab) => tab.id === activeTab.value)) {
      activeTab.value = list[0]?.id ?? CODE_TAB_ID
    }
  })

  watch(
    activeTab,
    (tabId) => {
      if (tabId === CODE_TAB_ID || tabId === LOGS_TAB_ID || tabId === NOTE_TAB_ID) {
        content.value = { status: 'idle' }
        return
      }
      void loadOutput(tabId)
    },
    { immediate: true },
  )

  watch(cellSnapshot, () => {
    if (![CODE_TAB_ID, LOGS_TAB_ID, NOTE_TAB_ID].includes(activeTab.value)) {
      void loadOutput(activeTab.value)
    }
  })

  return { tabs, activeTab, content }
}
