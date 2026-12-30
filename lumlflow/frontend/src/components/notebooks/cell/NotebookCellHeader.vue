<template>
  <header ref="headerRef" class="header" :class="{ 'doc-header': notebook }">
    <div class="header-left overflow-hidden">
      <component
        v-if="!notebook"
        :is="icon"
        :size="14"
        color="var(--p-button-text-secondary-color)"
        class="shrink-0"
      />
      <div class="header-text overflow-hidden">
        <div v-if="isRenaming" class="rename-block">
          <InputText
            ref="renameInputRef"
            v-model="renameValue"
            :disabled="isSaving"
            :title="CELL_NAME_HINT"
            class="max-w-40 max-h-6.5 rounded-none! shadow-none! border-x-0! border-t-0! px-0!"
            @keyup.enter="saveName"
          />
          <Button
            label="Save"
            severity="secondary"
            size="small"
            :loading="isSaving"
            @click="saveName"
          />
        </div>
        <h3 v-else class="truncate">{{ title }}</h3>
        <div v-if="costSeconds !== null" class="cost text-sm text-muted-color shrink-0">
          {{ costSeconds.toFixed(1) }}s
        </div>
      </div>
    </div>
    <div class="header-right shrink-0">
      <Button
        variant="outlined"
        severity="secondary"
        class="menu-button p-0 w-10 h-10"
        aria-label="Cell actions"
        aria-haspopup="menu"
        @click="menu?.toggle($event)"
      >
        <template #icon>
          <EllipsisVertical :size="14" />
        </template>
      </Button>
      <Menu ref="menu" :model="menuItems" popup :pt="CELL_HEADER_MENU_PT">
        <template #itemicon="{ item }">
          <component :is="(item as CellHeaderMenuItem).glyph" :size="14" class="shrink-0" />
        </template>
      </Menu>
    </div>
  </header>
</template>

<script setup lang="ts">
import type {
  CellHeaderMenuItem,
  NotebookCellHeaderProps,
} from '@/components/notebooks/cell/cell.interface'
import { Button, InputText, Menu, useToast } from 'primevue'
import { nextTick, ref, useTemplateRef } from 'vue'
import { onClickOutside, onKeyStroke } from '@vueuse/core'
import {
  CloudUpload,
  Copy,
  Download,
  EllipsisVertical,
  ExternalLink,
  Maximize2,
  Notebook,
  Pencil,
  Plus,
  Send,
  Trash2,
} from '@lucide/vue'
import { useCellActions } from '@/composables/useCellActions'
import { errorToast, successToast } from '@/toasts'
import { hasStoredOutputs, useFlowStore } from '@/store/flow'
import { useAuthStore } from '@/store/auth'
import { useDownload } from '@/hooks/useDownload'
import {
  CELL_HEADER_MENU_PT,
  CELL_NAME_HINT,
  getCellNameError,
} from '@/components/notebooks/cell/cell.const'

const props = defineProps<NotebookCellHeaderProps>()

const flowStore = useFlowStore()
const authStore = useAuthStore()
const toast = useToast()
const { duplicateCell, confirmDelete } = useCellActions()
const { download } = useDownload()

const menu = useTemplateRef<InstanceType<typeof Menu>>('menu')
const headerRef = useTemplateRef<HTMLElement>('headerRef')
const renameInputRef = useTemplateRef<{ $el: HTMLInputElement }>('renameInputRef')

const isRenaming = ref(false)
const renameValue = ref('')
const isSaving = ref(false)

async function onRename() {
  if (!flowStore.ensureOnLaneHead()) return
  renameValue.value = props.cell.slug
  isRenaming.value = true
  await nextTick()
  const input = renameInputRef.value?.$el
  if (!input) return
  input.focus()
  input.setSelectionRange(input.value.length, input.value.length)
}

function cancelRename() {
  isRenaming.value = false
}

async function saveName() {
  const name = renameValue.value.trim()
  if (name === props.cell.slug) {
    isRenaming.value = false
    return
  }

  const error = getCellNameError(
    name,
    flowStore.cells.map((cell) => cell.slug),
    props.cell.slug,
  )
  if (error) {
    toast.add(errorToast(new Error(error)))
    return
  }

  isSaving.value = true
  try {
    await flowStore.renameCell(props.cell.slug, name)
    toast.add(successToast('Cell renamed successfully'))
    isRenaming.value = false
  } catch (error) {
    toast.add(errorToast(error))
  } finally {
    isSaving.value = false
  }
}

onClickOutside(headerRef, cancelRename)
onKeyStroke('Escape', cancelRename)

async function onAddCellDownstream() {
  if (!flowStore.ensureOnLaneHead()) return
  try {
    const newSlug = await flowStore.addCellDownstream(props.cell.slug)
    flowStore.selectCell(newSlug)
    toast.add(successToast('Cell added downstream'))
  } catch (error) {
    toast.add(errorToast(error))
  }
}

async function onGoToNotebook() {
  if (await flowStore.setViewMode('notebook')) flowStore.selectCell(props.cell.slug)
}

async function onDownload() {
  try {
    const { source } = await flowStore.fetchCellSource(props.cell.slug)
    download(source, `${props.cell.slug}.py`, 'text/x-python')
  } catch (error) {
    toast.add(errorToast(error))
  }
}

async function onSendToAgent() {
  try {
    const text = await flowStore.copyCellContext(props.cell.slug)
    await navigator.clipboard.writeText(text)
    toast.add(successToast('Cell context copied to clipboard'))
  } catch (error) {
    toast.add(errorToast(error))
  }
}

function outputNameOfKind(kind: string): string | undefined {
  return Object.entries(props.cell.kinds).find(([, declared]) => declared === kind)?.[0]
}

function experimentOutputName(): string | undefined {
  return outputNameOfKind('experiment')
}

// A declared model is uploadable only once a run stored it: a never-run or
// failed cell has no model to send, whatever its manifest says.
function hasStoredModel(): boolean {
  return hasStoredOutputs(props.cell)
}

function modelOutputName(): string | undefined {
  return hasStoredModel() ? outputNameOfKind('model') : undefined
}

function modelOutputNames(): string[] {
  if (!hasStoredModel()) return []
  return Object.entries(props.cell.kinds)
    .filter(([, declared]) => declared === 'model')
    .map(([name]) => name)
}

// The daemon says why an experiment cannot be opened (never run, recorded in
// another tracker store, removed); a generic line would hide the fix.
function untrackedReason(tracker: { sentence?: string } | null | undefined): string {
  return tracker?.sentence || 'This experiment has not been tracked yet'
}

async function onOpenInExperiments() {
  const output = experimentOutputName()
  if (!output) return
  try {
    const asset = await flowStore.fetchAssetPreview(props.cell.slug, output)
    if (!asset.tracker?.url) {
      toast.add(errorToast(new Error(untrackedReason(asset.tracker))))
      return
    }
    window.open(asset.tracker.url, '_blank')
  } catch (error) {
    toast.add(errorToast(error))
  }
}

async function onPromoteToLuml() {
  if (experimentOutputName()) return promoteExperiment()
  return promoteModel()
}

async function promoteModel() {
  const output = modelOutputName()
  if (!output) return
  try {
    const asset = await flowStore.fetchAssetPreview(props.cell.slug, output)
    if (!asset.persisted) {
      toast.add(
        errorToast(new Error('This model has not been materialized yet. Run the cell first')),
      )
      return
    }
    if (await authStore.ensureAuth()) {
      flowStore.setUploadModelTarget({ slug: props.cell.slug, output })
    }
  } catch (error) {
    toast.add(errorToast(error))
  }
}

async function promoteExperiment() {
  const output = experimentOutputName()
  if (!output) return
  try {
    const asset = await flowStore.fetchAssetPreview(props.cell.slug, output)
    if (asset.tracker?.state !== 'ok') {
      toast.add(errorToast(new Error(untrackedReason(asset.tracker))))
      return
    }
    if (await authStore.ensureAuth()) {
      flowStore.setUploadExperimentTarget({
        slug: props.cell.slug,
        output,
        experimentId: asset.tracker.id,
        models: modelOutputNames(),
      })
    }
  } catch (error) {
    toast.add(errorToast(error))
  }
}

const menuItems: CellHeaderMenuItem[] = [
  {
    label: 'Expand',
    glyph: Maximize2,
    command: () => flowStore.setExpandedCellId(props.cell.slug),
  },
  { label: 'Rename', glyph: Pencil, command: onRename },
  {
    label: 'Duplicate',
    glyph: Copy,
    visible: !props.notebook,
    command: () => duplicateCell(props.cell.slug),
  },
  {
    label: 'Add cell downstream',
    glyph: Plus,
    command: onAddCellDownstream,
  },
  {
    label: 'Go to Notebook',
    glyph: Notebook,
    visible: !props.notebook,
    command: onGoToNotebook,
  },
  { separator: true },
  { label: 'Send to agent', glyph: Send, command: onSendToAgent },
  {
    label: 'Open in Experiments',
    glyph: ExternalLink,
    visible: () => experimentOutputName() !== undefined,
    command: onOpenInExperiments,
  },
  {
    label: 'Upload to LUML',
    glyph: CloudUpload,
    visible: () => modelOutputName() !== undefined || experimentOutputName() !== undefined,
    command: onPromoteToLuml,
  },
  { label: 'Download', glyph: Download, command: onDownload },
  { separator: true, visible: !props.notebook },
  {
    label: 'Delete from this lane',
    glyph: Trash2,
    class: 'notebook-cell-menu-danger',
    visible: !props.notebook,
    command: () => confirmDelete(props.cell.slug),
  },
]
</script>

<style scoped>
@reference "@/assets/css/index.css";

.header {
  @apply flex items-center justify-between gap-4 shrink-0;
}
.header-left {
  @apply flex items-center gap-1.5 min-h-10;
}
.rename-block {
  @apply flex items-center gap-2 mb-1;
}
.doc-header .header-left {
  min-height: 26px;
}
.header-text {
  @apply flex items-center gap-2 min-w-0;
}
.doc-header .header-text {
  @apply items-baseline gap-[8px];
}
.doc-header h3 {
  @apply text-[15px] font-semibold leading-[26px];
}
.doc-header .cost {
  font-size: 11px;
}
.doc-header .menu-button {
  width: 26px;
  height: 26px;
  border-color: transparent;
}
</style>

<style>
.notebook-cell-menu-danger .p-menu-item-content {
  color: var(--p-button-text-warn-color);
}
</style>
