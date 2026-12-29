<template>
  <LuiDialog v-model:visible="visible" style="width: 500px; --p-dialog-header-padding: 28px">
    <template #header><span style="text-transform: uppercase">add a new artifact</span></template>
    <form novalidate @submit="onSubmit">
      <div class="inputs">
        <LuiField v-slot="{ field }" name="name" class="field">
          <label for="name" class="label required">Name</label>
          <LuiInput v-bind="field" id="name" placeholder="Name your artifact" fluid />
        </LuiField>
        <LuiField v-slot="{ field }" name="type" class="field">
          <label for="type" class="label required">Type</label>
          <LuiSelect
            v-bind="field"
            :options="availableArtifactTypes"
            placeholder="Select artifact types"
            id="type"
          />
        </LuiField>
        <LuiField v-slot="{ field }" name="description" class="field">
          <label for="description" class="label">Description</label>
          <LuiTextarea
            v-bind="field"
            id="description"
            placeholder="Describe your artifact"
            style="height: 72px; resize: none"
          />
        </LuiField>
        <LuiField v-slot="{ field }" name="tags" class="field">
          <label for="tags" class="label">Tags</label>
          <LuiTagsInput
            v-bind="field"
            id="tags"
            placeholder="Type to add tags"
            suggest-on-input
            searchable
            :items="tags"
          />
        </LuiField>
      </div>
      <LuiField v-slot="{ field }" name="file" class="file-field">
        <FileInput
          id="artifact-file"
          :file="fileInfo"
          :error="fileError"
          :accept-text="fileInputAcceptText"
          upload-text="upload artifact file"
          @select-file="onSelectFile($event, field['onUpdate:modelValue'])"
          @remove-file="onSelectFile(null, field['onUpdate:modelValue'])"
          @focusout="field.onBlur"
        />
      </LuiField>
      <div v-if="loading" class="upload-section">
        <p class="upload-description">Artifact uploading</p>
        <LuiProgressBar :value="progress" aria-label="Artifact upload progress" showValue />
      </div>
      <LuiButton
        v-if="loading"
        type="button"
        fluid
        rounded
        severity="secondary"
        @click="visible = false"
      >
        Cancel
      </LuiButton>
      <LuiButton v-else type="submit" fluid rounded>Add</LuiButton>
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { artifactCreateResolver } from '@/utils/forms/resolvers'
import { useForm } from 'vee-validate'
import {
  LuiDialog,
  LuiButton,
  LuiInput,
  LuiField,
  LuiTextarea,
  LuiTagsInput,
  useToast,
  LuiProgressBar,
  LuiSelect,
} from '@luml/lui'
import { useArtifactUpload } from '@/hooks/useArtifactUpload'
import { simpleErrorToast } from '@/constants/toasts'
import { useArtifactsTags } from '@/hooks/useArtifactsTags'
import { getErrorMessage } from '@/helpers/helpers'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import {
  isCorrectFileName,
  isDatasetFile,
  isExperimentFile,
  isModelFile,
  isSkillFile,
} from '@/helpers/files'
import { useCollectionsStore } from '@/stores/collections'
import { OrbitCollectionTypeEnum } from '@/lib/api/orbit-collections/interfaces'
import FileInput from '@/components/ui/FileInput.vue'

interface FormData {
  name: string
  type: ArtifactTypeEnum
  description: string
  file: File | null
  tags: string[]
}

const makeInitialFormData = (): FormData => ({
  name: '',
  type: getInitialArtifactType(),
  description: '',
  file: null,
  tags: [],
})

const ARTIFACT_TYPE_OPTIONS = [
  { label: 'Model', value: ArtifactTypeEnum.model, disabled: false },
  { label: 'Dataset', value: ArtifactTypeEnum.dataset, disabled: false },
  { label: 'Experiment', value: ArtifactTypeEnum.experiment, disabled: false },
  { label: 'Skill', value: ArtifactTypeEnum.skill, disabled: false },
]

const { upload, progress } = useArtifactUpload()
let uploadController: AbortController | null = null
const { tags, loadTags } = useArtifactsTags()
const toast = useToast()
const route = useRoute()
const router = useRouter()
const collectionsStore = useCollectionsStore()

const visible = defineModel<boolean>('visible')
const loading = ref(false)
const {
  values: formData,
  handleSubmit,
  resetForm,
  setFieldValue,
} = useForm<FormData>({
  keepValuesOnUnmount: true,
  validationSchema: artifactCreateResolver,
  initialValues: makeInitialFormData(),
})
const fileError = ref(false)

const availableArtifactTypes = computed(() => {
  const collectionType = collectionsStore.currentCollection?.type
  if (collectionType === OrbitCollectionTypeEnum.model) {
    return ARTIFACT_TYPE_OPTIONS.filter((type) => type.value === ArtifactTypeEnum.model)
  } else if (collectionType === OrbitCollectionTypeEnum.dataset) {
    return ARTIFACT_TYPE_OPTIONS.filter((type) => type.value === ArtifactTypeEnum.dataset)
  } else if (collectionType === OrbitCollectionTypeEnum.experiment) {
    return ARTIFACT_TYPE_OPTIONS.filter((type) => type.value === ArtifactTypeEnum.experiment)
  } else if (collectionType === OrbitCollectionTypeEnum.skill) {
    return ARTIFACT_TYPE_OPTIONS.filter((type) => type.value === ArtifactTypeEnum.skill)
  } else if (collectionType === OrbitCollectionTypeEnum.mixed) {
    return ARTIFACT_TYPE_OPTIONS
  }
  return ARTIFACT_TYPE_OPTIONS
})

const fileInfo = computed(() => {
  const file = formData.file
  if (!file) return {}
  return {
    name: file.name,
    size: file.size,
  }
})

const fileInputAcceptText = computed(() => {
  if (formData.type === ArtifactTypeEnum.model) {
    return 'Accepts .luml, .dfs, .fnnx, .pyfnx file type'
  } else if (formData.type === ArtifactTypeEnum.experiment) {
    return 'Accepts .luml, .fnnx, .pyfnx, .tar file type'
  } else if (formData.type === ArtifactTypeEnum.dataset) {
    return 'Accepts .tar file type'
  } else if (formData.type === ArtifactTypeEnum.skill) {
    return 'Accepts a .luml skill artifact'
  } else return ''
})

function checkFileSize(size: number) {
  return size < 524288000
}

function onSelectFile(event: File | null, update: (file: File | null) => void): void {
  fileError.value = false
  if (!event) return update(null)
  const isFileNameCorrect = isCorrectFileName(event.name)
  const isCorrectFileFormat = checkFileFormat(event.name)
  const fileSizeCorrect = checkFileSize(event.size)
  if (isCorrectFileFormat && isFileNameCorrect && fileSizeCorrect) {
    update(event)
  } else {
    update(null)
    fileError.value = true
    if (!isFileNameCorrect) toast.add(simpleErrorToast('Incorrect file name'))
  }
}

function checkFileFormat(fileName: string) {
  if (formData.type === ArtifactTypeEnum.model) {
    return isModelFile(fileName)
  } else if (formData.type === ArtifactTypeEnum.experiment) {
    return isExperimentFile(fileName)
  } else if (formData.type === ArtifactTypeEnum.dataset) {
    return isDatasetFile(fileName)
  } else if (formData.type === ArtifactTypeEnum.skill) {
    return isSkillFile(fileName)
  }
  return false
}

function getInitialArtifactType() {
  const collectionType = collectionsStore.currentCollection?.type
  if (collectionType === OrbitCollectionTypeEnum.model) {
    return ArtifactTypeEnum.model
  } else if (collectionType === OrbitCollectionTypeEnum.dataset) {
    return ArtifactTypeEnum.dataset
  } else if (collectionType === OrbitCollectionTypeEnum.experiment) {
    return ArtifactTypeEnum.experiment
  } else if (collectionType === OrbitCollectionTypeEnum.skill) {
    return ArtifactTypeEnum.skill
  }
  return ArtifactTypeEnum.model
}

const onSubmit = handleSubmit(async () => {
  if (!formData.file || loading.value) return

  const controller = new AbortController()
  uploadController = controller
  const name = formData.name
  loading.value = true

  try {
    await upload(
      formData.file,
      formData.name,
      formData.type,
      formData.description,
      formData.tags,
      undefined,
      controller.signal,
    )
    toast.add({
      severity: 'success',
      summary: 'Success',
      detail: `${name} has been added to the collection successfully.`,
      action: {
        label: 'Go to Collections',
        onClick: () => router.push({ name: 'orbit-collections' }),
      },
      life: 5000,
    })
    if (!controller.signal.aborted) visible.value = false
  } catch (e) {
    if (!controller.signal.aborted)
      toast.add(simpleErrorToast(getErrorMessage(e, 'Failed file upload')))
  } finally {
    if (uploadController === controller) {
      loading.value = false
      uploadController = null
    }
  }
})

function reset() {
  uploadController?.abort()
  uploadController = null
  loading.value = false
  progress.value = null
  resetForm({ values: makeInitialFormData() })
  fileError.value = false
}

function resetFile(): void {
  setFieldValue('file', null, false)
  fileError.value = false
}

async function initTags() {
  try {
    await loadTags(
      String(route.params.organizationId),
      String(route.params.id),
      String(route.params.collectionId),
    )
  } catch (e: unknown) {
    const message = getErrorMessage(e, 'Failed to load tags')
    toast.add(simpleErrorToast(message))
  }
}

onBeforeUnmount(() => uploadController?.abort())

watch(
  visible,
  (val) => {
    if (val) initTags()
    else reset()
  },
  { flush: 'sync', immediate: true },
)

watch(() => formData.type, resetFile)
</script>

<style scoped>
.inputs {
  margin-bottom: 28px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.label {
  align-self: flex-start;
  font-size: 14px;
}

.file-field {
  margin-bottom: 28px;
}

.upload-section {
  margin-bottom: 28px;
}

.upload-description {
  margin-bottom: 8px;
}
</style>
