<template>
  <p v-if="isLoading" class="text-sm text-muted-color">Loading code…</p>
  <div v-else class="flex flex-col gap-2 nowheel nodrag">
    <div class="flex justify-end gap-2">
      <template v-if="isEditing">
        <LuiButton
          variant="text"
          severity="secondary"
          label="Cancel"
          size="small"
          :disabled="isSaving"
          @click="onCancel"
        />
        <LuiButton
          label="Save"
          size="small"
          :loading="isSaving"
          :disabled="isSaving"
          @click="onSave"
        />
      </template>
      <LuiButton
        v-else
        variant="text"
        severity="secondary"
        label="Edit"
        size="small"
        @click="onEdit"
      >
        <template #icon>
          <Pencil :size="14" />
        </template>
      </LuiButton>
    </div>

    <LuiMessage
      v-if="isConflicted"
      severity="warn"
      size="small"
      data-testid="edit-conflict"
      class="block!"
    >
      This cell changed after you started to edit it.
      <div class="flex gap-2 mt-2">
        <LuiButton label="Overwrite" size="small" :disabled="isSaving" @click="onOverwrite" />
        <LuiButton
          variant="text"
          severity="secondary"
          label="Keep theirs"
          size="small"
          :disabled="isSaving"
          @click="onKeepTheirs"
        />
      </div>
    </LuiMessage>

    <LuiCodeView
      v-if="isEditing"
      v-model="draftSource"
      :aria-label="`source of ${props.slug}`"
      :max-height="props.fullHeight ? 'none' : '18rem'"
    />
    <LuiCodeView
      v-else
      :model-value="source"
      readonly
      :aria-label="`source of ${props.slug}, read only`"
      :max-height="props.fullHeight ? 'none' : '18rem'"
    />

    <CreateLaneDialog
      v-if="editContext"
      v-model:visible="isForkPromptVisible"
      fork-required
      :from="editContext.branch"
      @created="onForked"
    />
  </div>
</template>

<script setup lang="ts">
import type { NotebookCodeProps } from '@/components/notebooks/cell/cell.interface'
import { computed, onUnmounted, ref, useId, watch } from 'vue'
import { LuiButton, LuiMessage, LuiCodeView, useToast } from '@luml/lui'
import { Pencil } from '@lucide/vue'
import { errorToast, successToast } from '@/toasts'
import { useFlowStore, type CellEditContext } from '@/store/flow'
import { useCellPanelPayload } from '@/composables/useCellPanelPayload'
import { WorkspaceRefusedError } from '@/api/slices/workspace/workspace.api'
import CreateLaneDialog from '@/components/notebooks/lanes/CreateLaneDialog.vue'
import { useDiscardConfirm } from '@/composables/useDiscardConfirm'

const props = defineProps<NotebookCodeProps>()

const flowStore = useFlowStore()
const toast = useToast()
const { confirmDiscard } = useDiscardConfirm()
const editorId = useId()

const source = ref('')
const loadedContext = ref<CellEditContext | null>(null)
const draftSource = ref('')
const originalSource = ref('')
const editContext = ref<CellEditContext | null>(null)
const isEditing = ref(false)
const isSaving = ref(false)
const isConflicted = ref(false)
const isForkPromptVisible = ref(false)
const isDirty = computed(() => isEditing.value && draftSource.value !== originalSource.value)

const { isLoading, reload: load } = useCellPanelPayload({
  slug: () => props.slug,
  follows: (cell) => cell.changed_step,
  fetch: () => flowStore.fetchCellSource(props.slug),
  onLoaded: (loaded) => {
    source.value = loaded.source
    loadedContext.value = loaded.context
  },
  onFailed: (error) => toast.add(errorToast(error, 'Failed to load code')),
})

flowStore.registerCodeEditor(editorId, { isDirty: () => isDirty.value, close: closeEditing })
onUnmounted(() => flowStore.unregisterCodeEditor(editorId))

watch(
  () => props.slug,
  () => {
    closeEditing()
    isForkPromptVisible.value = false
  },
)

function onEdit() {
  if (!flowStore.ensureOnLaneHead()) return
  if (!loadedContext.value) return
  draftSource.value = source.value
  originalSource.value = source.value
  editContext.value = loadedContext.value
  isEditing.value = true
}

function closeEditing() {
  isEditing.value = false
  isConflicted.value = false
  editContext.value = null
}

async function onCancel() {
  if (isDirty.value && !(await confirmDiscard())) return
  closeEditing()
}

async function onSave() {
  const context = editContext.value
  if (!context) return
  isSaving.value = true
  try {
    if (await flowStore.isLaneBehindHead(context.branch, context.flow)) {
      isForkPromptVisible.value = true
      return
    }
    await land(context)
  } catch (error) {
    toast.add(errorToast(error, 'Failed to save code'))
  } finally {
    isSaving.value = false
  }
}

async function onForked(lane: string) {
  if (!editContext.value) return
  editContext.value = { ...editContext.value, branch: lane }
  isSaving.value = true
  try {
    await land(editContext.value)
  } finally {
    isSaving.value = false
  }
}

async function onOverwrite() {
  if (!editContext.value) return
  isSaving.value = true
  try {
    await land(editContext.value, { force: true })
  } finally {
    isSaving.value = false
  }
}

async function onKeepTheirs() {
  closeEditing()
  await load()
}

async function land(context: CellEditContext, options: { force?: boolean } = {}) {
  try {
    await flowStore.editCellSource(props.slug, draftSource.value, context, options)
  } catch (error) {
    if (error instanceof WorkspaceRefusedError && error.kind === 'EditConflict') {
      isConflicted.value = true
      return
    }
    isConflicted.value = false
    toast.add(errorToast(error, 'Failed to save code'))
    return
  }
  toast.add(successToast('Code saved successfully'))
  closeEditing()
  await load()
}
</script>
