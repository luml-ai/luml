<template>
  <LuiButton
    variant="text"
    severity="secondary"
    v-tooltip="organizationStore.readOnlyReason ?? 'Link to track'"
    :disabled="!!organizationStore.readOnlyReason"
    @click="visible = true"
  >
    <template #icon>
      <TrainTrack :size="14" />
    </template>
  </LuiButton>
  <UiDialogRight
    v-model:visible="visible"
    :icon="TrainTrack"
    title="LINK ARTIFACT TO TRACK"
    :footer-actions="footerActions"
  >
    <form id="link-artifact-to-track-form" class="form" novalidate @submit="onSubmit">
      <LuiField name="track_id" v-slot="{ field }">
        <TracksSelect
          v-bind="field"
          :disabled="false"
          :organization-id="organizationId"
          :orbit-id="orbitId"
          required
          :types="[props.artifactType]"
          :hidden-tracks="props.existingTracks.map((track) => track.id)"
        />
      </LuiField>
      <StageSelect :options="tracksStore.trackStages" show-clear />
      <StageWarning
        v-if="artifactWithSelectedStage"
        :artifact="artifactWithSelectedStage"
        :allow-reassignment="false"
      />
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import type { ArtifactTrack, ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import type { TrackEntry, TrackEntryCreateIn } from '@/lib/api/orbit-tracks/interfaces'
import { useForm } from 'vee-validate'
import { computed, onBeforeUnmount, ref, watch, watchEffect } from 'vue'
import { LuiButton, LuiField, useToast } from '@luml/lui'
import { TrainTrack } from '@lucide/vue'
import { useRoute } from 'vue-router'
import { useTracksStore } from '@/stores/tracks'
import { useOrganizationStore } from '@/stores/organization'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import { useArtifactLinksStore } from '@/stores/artifact-links/artifact-links'
import z from 'zod'
import TracksSelect from './TracksSelect.vue'
import UiDialogRight, { type FooterActions } from '../ui/dialogs/UiDialogRight.vue'
import StageSelect from './StageSelect.vue'
import StageWarning from './StageWarning.vue'

interface Props {
  artifactId: string
  artifactType: ArtifactTypeEnum
  existingTracks: ArtifactTrack[]
}

interface Emits {
  (e: 'tracks-changed'): void
}

const props = defineProps<Props>()

const emit = defineEmits<Emits>()

const route = useRoute()

const toast = useToast()

const tracksStore = useTracksStore()

const organizationStore = useOrganizationStore()

const artifactLinksStore = useArtifactLinksStore()

const organizationId = computed(() => String(route.params.organizationId))
const orbitId = computed(() => String(route.params.id))
const footerActions = computed<FooterActions>(() => {
  return {
    rightButton: {
      props: {
        label: 'Link to track',
        type: 'submit',
        form: 'link-artifact-to-track-form',
        loading: saveLoading.value,
        disabled: submitDisabled.value,
      },
    },
  }
})

const visible = ref(false)

const saveLoading = ref(false)

const stagesLoading = ref(false)

const artifactWithSelectedStage = ref<TrackEntry | null>(null)
let stageRequest = 0

const schema = z.object({
  track_id: z.string().min(1).max(100),
  stage_id: z.string().min(1).max(100).optional(),
})

const { values, handleSubmit, resetForm, setFieldValue } = useForm({
  validationSchema: schema,
  initialValues: { track_id: '', stage_id: undefined },
})
const submitDisabled = computed(() => {
  return !values.track_id || !!artifactWithSelectedStage.value
})

async function getTrackStages(trackId: string) {
  try {
    stagesLoading.value = true
    await tracksStore.listStages(trackId)
  } catch {
    toast.add(simpleErrorToast('Failed to load stages'))
  } finally {
    stagesLoading.value = false
  }
}

const onSubmit = handleSubmit(async (values) => {
  if (submitDisabled.value) return

  try {
    saveLoading.value = true
    const { track_id, stage_id } = values
    const payload: TrackEntryCreateIn = {
      artifact_id: props.artifactId,
    }
    if (stage_id) {
      payload.stage_id = stage_id
    }
    await artifactLinksStore.addEntry(track_id, payload)
    emit('tracks-changed')
    toast.add(simpleSuccessToast('Artifact linked to track'))
    visible.value = false
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to link artifact to track')))
  } finally {
    saveLoading.value = false
  }
})

async function getArtifactWithSelectedStage(trackId: string, stageId: string) {
  const request = ++stageRequest
  artifactWithSelectedStage.value = null
  try {
    const artifact = await artifactLinksStore.getEntryByStage(trackId, stageId)
    if (request === stageRequest) artifactWithSelectedStage.value = artifact
  } catch {
    if (request === stageRequest) artifactWithSelectedStage.value = null
  }
}

watch(
  () => values.track_id,
  (value) => {
    if (value) {
      setFieldValue('stage_id', undefined)
      getTrackStages(value)
    } else {
      tracksStore.resetTrackStages()
    }
  },
)

watch(visible, (value) => {
  if (value) {
    resetForm()
  }
})

watchEffect(() => {
  stageRequest++
  const trackId = values.track_id
  const stageId = values.stage_id
  if (!trackId || !stageId) {
    artifactWithSelectedStage.value = null
    return
  }
  getArtifactWithSelectedStage(trackId, stageId)
})

onBeforeUnmount(() => {
  stageRequest++
  tracksStore.reset()
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
