<template>
  <UiDialogRight
    :visible="tracksStore.editorVisible"
    :icon="Bolt"
    title="TRACK settings"
    :footer-actions="footerActions"
    @update:visible="updateVisible"
  >
    <form id="track-edit-form" class="form" novalidate @submit="submit">
      <div class="inputs">
        <LuiField name="name" v-slot="{ field }" class="field">
          <label for="name" class="label">Name</label>
          <LuiInput v-bind="field" id="name" placeholder="Name your track" fluid />
        </LuiField>
        <LuiField name="description" v-slot="{ field }" class="field">
          <label for="description" class="label">Description</label>
          <LuiTextarea
            v-bind="field"
            id="description"
            placeholder="Describe your track"
            class="textarea"
            fluid
          />
        </LuiField>
        <LuiField name="stages" v-slot="{ field }" class="field">
          <label for="stages" class="label">Stages</label>
          <LuiTagsInput
            v-bind="field"
            id="stages"
            placeholder="Type to add stages"
            :items="['Production', 'Pre-Production', 'Staging']"
            :itemsTooltips="stagesTooltips"
            :disabledValues="lockedStages"
          />
        </LuiField>
      </div>
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import type { TrackStage, TrackUpdateIn } from '@/lib/api/orbit-tracks/interfaces'
import { LuiInput, LuiField, LuiTagsInput, LuiTextarea, useToast, useConfirm } from '@luml/lui'
import { useTracksStore } from '@/stores/tracks'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { Bolt } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { useForm } from 'vee-validate'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { getErrorMessage, type ApiError } from '@/helpers/helpers'
import { deleteTrackConfirmOptions } from '@/constants/confirm'
import z from 'zod'
import UiDialogRight, { type FooterActions } from '../ui/dialogs/UiDialogRight.vue'

const tracksStore = useTracksStore()
const orbitsStore = useOrbitsStore()
const organizationStore = useOrganizationStore()
const canDelete = computed(
  () => !!orbitsStore.getCurrentOrbitPermissions?.track?.includes(PermissionEnum.delete),
)
const toast = useToast()
const confirm = useConfirm()

const schema = z.object({
  name: z.string().min(1, 'Name is required').max(100, 'Name must be at most 100 characters'),
  description: z.string().max(1000, 'Description must be at most 1000 characters').optional(),
  stages: z
    .array(z.string())
    .refine(
      (stages) => stages.length > 0 || !stagesChanged(stages),
      'At least one stage is required',
    )
    .refine((stages) => stages.every((stage) => stage.length > 0), 'Stage name is required')
    .refine(
      (stages) => stages.every((stage) => stage.length <= 100),
      'Stage names must be at most 100 characters',
    ),
})

const {
  handleSubmit,
  values,
  resetForm,
  setFieldValue,
  isSubmitting: saveLoading,
} = useForm({ validationSchema: schema })

const deleteLoading = ref(false)

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: canDelete.value
      ? {
          props: {
            label: 'Delete track',
            severity: 'warn',
            variant: 'outlined',
            loading: deleteLoading.value,
            onClick: onDeleteClick,
          },
        }
      : undefined,
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'track-edit-form',
        loading: saveLoading.value,
        disabled: saveLoading.value || !!readOnlySaveReason.value,
      },
      tooltip: readOnlySaveReason.value,
    },
  }
})

const addsStages = computed(() => {
  const existing = new Set(tracksStore.editableTrack?.stages.map((stage) => stage.name) ?? [])
  return values.stages?.some((name) => !existing.has(name))
})

const readOnlySaveReason = computed(() =>
  addsStages.value ? organizationStore.readOnlyReason : null,
)

const stagesTooltips = computed(() => {
  return lockedStages.value.reduce(
    (acc, stage) => {
      acc[stage] = `This stage was linked to an artifact. To remove it, unlink the stage.`
      return acc
    },
    {} as Record<string, string>,
  )
})

const lockedStages = computed(() => {
  return (
    tracksStore.editableTrack?.stages.filter((stage) => stage.is_used).map((stage) => stage.name) ??
    []
  )
})

function stagesChanged(names: string[]) {
  const original = tracksStore.editableTrack?.stages.map((stage) => stage.name) ?? []
  return names.length !== original.length || names.some((name, index) => name !== original[index])
}

function buildStagesPayload(snapshot: TrackStage[], names: string[]) {
  return {
    stages: names.map((name) => {
      const existingStage = snapshot.find((stage) => stage.name === name)
      return existingStage ? { id: existingStage.id, name } : { name }
    }),
    expected_stage_ids: snapshot.map((stage) => stage.id),
  }
}

async function reloadStages(trackId: string) {
  const stages = await tracksStore.refreshTrackStages(trackId)
  setFieldValue(
    'stages',
    stages.map((stage) => stage.name),
  )
}

function updateVisible(visible: boolean) {
  if (!visible) tracksStore.hideEditor()
}

function onDeleteClick() {
  if (!canDelete.value) return
  confirm.require(deleteTrackConfirmOptions(deleteTrack, lockedStages.value))
}

async function deleteTrack() {
  if (!canDelete.value) return
  try {
    if (!tracksStore.editableTrack?.id) throw new Error('Track ID is required')
    deleteLoading.value = true
    await tracksStore.deleteTrack(tracksStore.editableTrack.id)
    toast.add(simpleSuccessToast('Track has been successfully deleted'))
    tracksStore.hideEditor()
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to delete track')))
  } finally {
    deleteLoading.value = false
  }
}

const submit = handleSubmit(async (values) => {
  if (readOnlySaveReason.value) return
  const { name, description, stages } = values
  const track = tracksStore.editableTrack
  const sendsStages = !!track && stagesChanged(stages)
  try {
    if (!track?.id) throw new Error('Track ID is required')
    const payload: TrackUpdateIn = { name, description }
    if (sendsStages) Object.assign(payload, buildStagesPayload(track.stages, stages))
    await tracksStore.updateTrack(track.id, payload)
    tracksStore.hideEditor()
    toast.add(simpleSuccessToast('Track has been successfully updated'))
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to update track')))
    if (sendsStages && track && (error as ApiError)?.response?.status === 409) {
      await reloadStages(track.id).catch(() => undefined)
    }
  }
})

watch(
  () => tracksStore.editableTrack?.id,
  () => {
    const track = tracksStore.editableTrack
    if (!track) return
    resetForm({
      values: {
        name: track.name,
        description: track.description ?? '',
        stages: track.stages.map((stage) => stage.name),
      },
    })
  },
  { immediate: true },
)
</script>

<style scoped>
.inputs {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 28px;
}
.field {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 7px;
}
.textarea {
  height: 72px;
  resize: none;
}
</style>
