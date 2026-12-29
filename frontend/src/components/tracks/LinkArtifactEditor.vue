<template>
  <UiDialogRight
    :visible="!!artifactLinksStore.editableEntry"
    :icon="Bolt"
    title="ARTIFACT settings"
    :footer-actions="footerActions"
    @update:visible="onVisibleChange"
  >
    <form id="link-artifact-edit-form" class="form" novalidate @submit="onSubmit">
      <LuiField name="artifact_name" label="Name" v-slot="{ field }">
        <LuiInput v-bind="field" fluid disabled />
      </LuiField>
      <LuiField name="artifact_description" label="Description" v-slot="{ field }">
        <LuiTextarea v-bind="field" class="textarea" fluid disabled placeholder="-" />
      </LuiField>
      <StageSelect :options="tracksStore.trackStages" show-clear />
      <StageWarning v-if="artifactWithSelectedStage" :artifact="artifactWithSelectedStage" />
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import type { TrackEntry } from '@/lib/api/orbit-tracks/interfaces'
import { useArtifactLinksStore } from '@/stores/artifact-links/artifact-links'
import { computed, ref, watch, watchEffect } from 'vue'
import { useForm } from 'vee-validate'
import { LuiInput, LuiTextarea, useToast, useConfirm, LuiField } from '@luml/lui'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import { Bolt } from '@lucide/vue'
import { deleteTrackEntryConfirmOptions, patchTrackEntryConfirmOptions } from '@/constants/confirm'
import { useTracksStore } from '@/stores/tracks'
import z from 'zod'
import UiDialogRight, { type FooterActions } from '../ui/dialogs/UiDialogRight.vue'
import StageSelect from './StageSelect.vue'
import StageWarning from './StageWarning.vue'

const artifactLinksStore = useArtifactLinksStore()
const toast = useToast()
const confirm = useConfirm()
const tracksStore = useTracksStore()

const saveLoading = ref(false)
const deleteLoading = ref(false)
const artifactWithSelectedStage = ref<TrackEntry | null>(null)
let stageRequest = 0

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: {
      props: {
        label: 'Unlink artifact',
        severity: 'warn',
        variant: 'outlined',
        loading: deleteLoading.value,
        onClick: onDeleteClick,
      },
    },
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'link-artifact-edit-form',
        loading: saveLoading.value,
        disabled: saveLoading.value,
      },
    },
  }
})

const schema = z.object({
  artifact_name: z.string().min(1).max(100),
  artifact_description: z.string().max(255).nullish(),
  stage_id: z.string().min(1).max(100).nullish(),
})

function onVisibleChange(visible: boolean) {
  if (visible) return
  else artifactLinksStore.hideEditor()
}

const { values, handleSubmit, resetForm } = useForm({ validationSchema: schema })
const onSubmit = handleSubmit(async (values) => {
  const stage_id = values.stage_id ?? null
  if (artifactWithSelectedStage.value) {
    confirm.require(patchTrackEntryConfirmOptions(() => patchEntry(stage_id, true)))
  } else {
    await patchEntry(stage_id, false)
  }
})

async function patchEntry(stageId: string | null, force: boolean) {
  if (!artifactLinksStore.editableEntry) return
  try {
    saveLoading.value = true
    await artifactLinksStore.patchEntry(
      artifactLinksStore.editableEntry.track_id,
      artifactLinksStore.editableEntry.id,
      { stage_id: stageId },
      force,
    )
    toast.add(simpleSuccessToast('Artifact updated'))
    artifactLinksStore.clearSelectedEntries()
    artifactLinksStore.hideEditor()
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to update artifact')))
  } finally {
    saveLoading.value = false
  }
}

function onDeleteClick() {
  if (!artifactLinksStore.editableEntry) return
  confirm.require(deleteTrackEntryConfirmOptions(deleteEntry, [artifactLinksStore.editableEntry]))
}

async function deleteEntry() {
  if (!artifactLinksStore.editableEntry) return
  try {
    deleteLoading.value = true
    await artifactLinksStore.deleteEntry(
      artifactLinksStore.editableEntry.track_id,
      artifactLinksStore.editableEntry.id,
    )
    toast.add(
      simpleSuccessToast(
        `${artifactLinksStore.editableEntry.artifact_name} has been unlinked from the track successfully.`,
      ),
    )
    artifactLinksStore.clearSelectedEntries()
    artifactLinksStore.hideEditor()
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to unlink artifact')))
  } finally {
    deleteLoading.value = false
  }
}

async function getArtifactWithSelectedStage(trackId: string, stageId: string) {
  const request = ++stageRequest
  artifactWithSelectedStage.value = null
  try {
    const artifact = await artifactLinksStore.getEntryByStage(trackId, stageId)
    if (request !== stageRequest || values.stage_id !== stageId) return
    if (artifact.id !== artifactLinksStore.editableEntry?.id) {
      artifactWithSelectedStage.value = artifact
    }
  } catch {
    if (request === stageRequest && values.stage_id === stageId) {
      artifactWithSelectedStage.value = null
    }
  }
}

watch(
  () => artifactLinksStore.editableEntry,
  (entry) => {
    if (!entry) return
    resetForm({
      values: {
        artifact_name: entry.artifact_name ?? '',
        artifact_description: entry.artifact_description,
        stage_id: entry.stage_id,
      },
    })
  },
  { immediate: true },
)

watchEffect(() => {
  stageRequest++
  artifactWithSelectedStage.value = null
  if (!artifactLinksStore.editableEntry) return
  const stageId = values.stage_id
  if (!stageId) return
  getArtifactWithSelectedStage(artifactLinksStore.editableEntry.track_id, stageId)
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.textarea {
  height: 71px;
  resize: none;
}
</style>
