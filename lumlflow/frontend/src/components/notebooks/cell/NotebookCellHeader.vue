<template>
  <header ref="headerRef" class="header">
    <div class="header-left overflow-hidden">
      <component
        :is="icon"
        :size="14"
        color="var(--p-button-text-secondary-color)"
        class="mt-1 shrink-0"
      />
      <div class="overflow-hidden">
        <div v-if="isRenaming" class="rename-block">
          <LuiInput
            aria-label="Cell name"
            v-model="renameValue"
            :disabled="isSaving"
            :title="CELL_NAME_HINT"
            class="max-w-40 max-h-6.5 rounded-none! shadow-none! border-x-0! border-t-0! px-0!"
            @keyup.enter="saveName"
          />
          <LuiButton
            label="Save"
            severity="secondary"
            size="small"
            :loading="isSaving"
            @click="saveName"
          />
        </div>
        <h3 v-else class="truncate">{{ title }}</h3>
        <div v-if="costSeconds !== null" class="text-sm text-muted-color">
          {{ costSeconds.toFixed(1) }}s
        </div>
      </div>
    </div>
    <div class="header-right shrink-0">
      <LuiMenu
        :model="menuItems"
        align="end"
        class="bg-(--p-card-background)!"
        @close-auto-focus="isRenaming && $event.preventDefault()"
      >
        <template #trigger>
          <LuiButton
            variant="outlined"
            severity="secondary"
            class="p-0 w-10! h-10!"
            aria-label="Cell actions"
          >
            <template #icon><EllipsisVertical :size="14" /></template>
          </LuiButton>
        </template>
        <template #item="{ item }">
          <span
            class="flex items-center gap-(--p-menu-item-gap)"
            :class="{ 'text-(--p-button-text-warn-color)': item.command === onDelete }"
          >
            <component :is="item.icon" :size="14" class="shrink-0" />
            {{ item.label }}
          </span>
        </template>
      </LuiMenu>
    </div>
  </header>
</template>

<script setup lang="ts">
import type { NotebookCellHeaderProps } from '@/components/notebooks/cell/cell.interface'
import { LuiButton, LuiInput, LuiMenu, useConfirm, useToast, type MenuItem } from '@luml/lui'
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
  Workflow,
} from '@lucide/vue'
import { deleteCellConfirmOptions } from '@/confirm/confirm'
import { errorToast, successToast } from '@/toasts'
import { hasStoredOutputs, useFlowStore } from '@/store/flow'
import { useAuthStore } from '@/store/auth'
import { useDownload } from '@/hooks/useDownload'
import { CELL_NAME_HINT, getCellNameError } from '@/components/notebooks/cell/cell.const'

const props = defineProps<NotebookCellHeaderProps>()

const flowStore = useFlowStore()
const authStore = useAuthStore()
const toast = useToast()
const confirm = useConfirm()
const { download } = useDownload()

const headerRef = useTemplateRef<HTMLElement>('headerRef')

const isRenaming = ref(false)
const renameValue = ref('')
const isSaving = ref(false)

async function onRename() {
  if (!flowStore.ensureOnLaneHead()) return
  renameValue.value = props.cell.slug
  isRenaming.value = true
  await nextTick()
  const input = headerRef.value?.querySelector('input')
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

async function onDuplicate() {
  if (!flowStore.ensureOnLaneHead()) return
  try {
    const newSlug = await flowStore.duplicateCell(props.cell.slug)
    flowStore.selectCell(newSlug)
    toast.add(successToast('Cell duplicated successfully'))
  } catch (error) {
    toast.add(errorToast(error))
  }
}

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

async function onGoToCanvas() {
  if (await flowStore.setViewMode('canvas')) flowStore.selectCell(props.cell.slug)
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

function onDelete() {
  if (!flowStore.ensureOnLaneHead()) return
  confirm.require(deleteCellConfirmOptions(onDeleteConfirm, props.cell.slug))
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

async function onDeleteConfirm() {
  try {
    await flowStore.deleteCell(props.cell.slug)
    toast.add(successToast('Cell deleted successfully'))
  } catch (error) {
    toast.add(errorToast(error))
  }
}

const menuItems: MenuItem[] = [
  {
    label: 'Expand',
    icon: Maximize2,
    command: () => flowStore.setExpandedCellId(props.cell.slug),
  },
  { label: 'Rename', icon: Pencil, command: onRename },
  { label: 'Duplicate', icon: Copy, command: onDuplicate },
  {
    label: 'Add cell downstream',
    icon: Plus,
    command: onAddCellDownstream,
  },
  {
    label: 'Go to Notebook',
    icon: Notebook,
    visible: () => flowStore.viewMode === 'canvas',
    command: onGoToNotebook,
  },
  {
    label: 'Go to Canvas',
    icon: Workflow,
    visible: () => flowStore.viewMode === 'notebook',
    command: onGoToCanvas,
  },
  { separator: true },
  { label: 'Send to agent', icon: Send, command: onSendToAgent },
  {
    label: 'Open in Experiments',
    icon: ExternalLink,
    visible: () => experimentOutputName() !== undefined,
    command: onOpenInExperiments,
  },
  {
    label: 'Upload to LUML',
    icon: CloudUpload,
    visible: () => modelOutputName() !== undefined || experimentOutputName() !== undefined,
    command: onPromoteToLuml,
  },
  { label: 'Download', icon: Download, command: onDownload },
  { separator: true },
  {
    label: 'Delete from this lane',
    icon: Trash2,
    command: onDelete,
  },
]
</script>

<style scoped>
@reference "@/assets/css/index.css";

.header {
  @apply flex items-center justify-between gap-4 shrink-0;
}
.header-left {
  @apply flex items-center gap-1 min-h-10;
}
.rename-block {
  @apply flex items-center gap-2 mb-1;
}
.status-circle {
  @apply w-5 h-5 shrink-0 rounded-full bg-(--p-toast-success-background) border border-(--p-toast-success-border-color) flex items-center justify-center;
}
.status-circle::before {
  @apply content-[''] w-3 h-3 rounded-full bg-(--p-badge-success-background) shadow-[0px_2px_8px_0px_#22C55E80];
}
</style>
