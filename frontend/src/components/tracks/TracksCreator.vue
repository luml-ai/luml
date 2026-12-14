<template>
  <LuiDialog
    :visible="tracksStore.creatorVisible"
    header="CREATE A NEW TRACK"
    modal
    :draggable="false"
    style="width: 500px; --p-dialog-header-padding: 28px; --p-dialog-title-font-size: 20px"
    @update:visible="onVisibleChange"
  >
    <form novalidate @submit="onSubmit">
      <div class="inputs">
        <LuiField name="name" v-slot="{ field }" class="field">
          <label for="name" class="label required">Name</label>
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
        <LuiField name="type" v-slot="{ field }" class="field">
          <label for="type" class="label required">Type</label>
          <LuiSelect
            v-bind="field"
            id="type"
            fluid
            :options="ARTIFACT_TYPE_OPTIONS"
            placeholder="Select artifacts type"
          />
        </LuiField>
        <LuiField name="stages" v-slot="{ field }" class="field">
          <label for="stages" class="label">Stages</label>
          <LuiTagsInput
            v-bind="field"
            id="stages"
            placeholder="Type to add stages"
            :items="['Production', 'Pre-Production', 'Staging']"
          />
        </LuiField>
      </div>
      <LuiButton
        type="submit"
        label="Create"
        fluid
        rounded
        :loading="loading"
        :disabled="loading"
      />
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import type { TrackCreateIn } from '@/lib/api/orbit-tracks/interfaces'
import {
  LuiButton,
  LuiDialog,
  LuiInput,
  LuiField,
  LuiTagsInput,
  LuiSelect,
  LuiTextarea,
  useToast,
} from '@luml/lui'
import { ARTIFACT_TYPE_OPTIONS } from './tracks.const'
import { useTracksStore } from '@/stores/tracks'
import { useForm } from 'vee-validate'
import { watch } from 'vue'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { getErrorMessage } from '@/helpers/helpers'
import z from 'zod'

const tracksStore = useTracksStore()

const toast = useToast()

const schema = z.object({
  name: z.string().min(1, 'Name is required').max(100, 'Name must be at most 100 characters'),
  description: z.string().max(255, 'Description must be at most 255 characters').optional(),
  type: z.nativeEnum(ArtifactTypeEnum, { error: 'Type is required' }),
  stages: z
    .array(z.string())
    .min(1, 'At least one stage is required')
    .refine((stages) => stages.every((stage) => stage.length > 0), 'Stage name is required')
    .refine(
      (stages) => stages.every((stage) => stage.length <= 100),
      'Stage names must be at most 100 characters',
    ),
})

const {
  handleSubmit,
  resetForm,
  isSubmitting: loading,
} = useForm({
  validationSchema: schema,
  initialValues: { name: '', description: '', stages: ['Production', 'Pre-Production', 'Staging'] },
})
watch(
  () => tracksStore.creatorVisible,
  (open) => {
    if (open) resetForm()
  },
)

function onVisibleChange(value: boolean) {
  if (value) {
    tracksStore.showCreator()
  } else {
    tracksStore.hideCreator()
  }
}

const onSubmit = handleSubmit(async (values) => {
  try {
    const { name, description, type: artifact_type, stages } = values
    const payload: TrackCreateIn = {
      name,
      artifact_type,
      description,
      stages,
    }
    await tracksStore.createTrack(payload)
    tracksStore.hideCreator()
    toast.add(simpleSuccessToast('Track has been successfully created'))
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to create track')))
  }
})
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
