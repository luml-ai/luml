<template>
  <Dialog
    v-model:visible="visible"
    header="add a new artifact"
    modal
    :draggable="false"
    :pt="dialogPt"
  >
    <Form
      v-if="visible"
      :initial-values="formData"
      :resolver="artifactCreateResolver"
      @submit="onSubmit"
    >
      <div class="inputs">
        <div class="field">
          <label for="name" class="label required">Name</label>
          <InputText
            v-model="formData.name"
            id="name"
            name="name"
            placeholder="Name your artifact"
            fluid
          />
        </div>
        <div class="field">
          <label for="type" class="label required">Type</label>
          <Select
            v-model="formData.type"
            :options="availableArtifactTypes"
            option-label="label"
            option-value="value"
            option-disabled="disabled"
            placeholder="Select artifact types"
            name="type"
            id="type"
          ></Select>
        </div>
        <div class="field">
          <label for="description" class="label">Description</label>
          <Textarea
            v-model="formData.description"
            name="description"
            id="description"
            placeholder="Describe your artifact"
            style="height: 72px; resize: none"
          ></Textarea>
        </div>
        <div class="field">
          <label for="tags" class="label">Tags</label>
          <AutoComplete
            v-model="formData.tags"
            id="tags"
            name="tags"
            placeholder="Type to add tags"
            fluid
            multiple
            :suggestions="autocompleteItems"
            @complete="searchTags"
          ></AutoComplete>
        </div>
      </div>
      <FileInput
        id="artifact-file"
        :file="fileInfo"
        :error="fileError"
        :accept-text="fileInputAcceptText"
        upload-text="upload artifact file"
        class="file-field"
        @select-file="onSelectFile"
        @remove-file="onRemoveFile"
      />
      <div v-if="loading" class="upload-section">
        <p class="upload-description">Artifact uploading</p>
        <ProgressBar
          :value="progress ?? undefined"
          :mode="progress === null ? 'indeterminate' : 'determinate'"
          aria-label="Artifact upload progress"
          showValue
        />
      </div>
      <Button
        v-if="loading"
        type="button"
        fluid
        rounded
        severity="secondary"
        @click="visible = false"
      >
        Cancel
      </Button>
      <Button v-else type="submit" fluid rounded>Add</Button>
    </Form>
  </Dialog>
</template>

<script setup lang="ts">
import type { AutoCompleteCompleteEvent, DialogPassThroughOptions } from 'primevue'
import type { FormSubmitEvent } from '@primevue/forms'
import { useRoute } from 'vue-router'
import { computed, onBeforeMount, onBeforeUnmount, ref, watch } from 'vue'
import { artifactCreateResolver } from '@/utils/forms/resolvers'
import { Form } from '@primevue/forms'
import {
  Dialog,
  Button,
  InputText,
  Textarea,
  AutoComplete,
  useToast,
  ProgressBar,
  Select,
} from 'primevue'
import { useArtifactUpload } from '@/hooks/useArtifactUpload'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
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

const dialogPt: DialogPassThroughOptions = {
  root: {
    style: 'max-width: 500px; width: 100%;',
  },
  header: {
    style: 'padding: 28px; text-transform: uppercase; font-size: 20px;',
  },
  content: {
    style: 'padding: 0 28px 28px;',
  },
}

const makeInitialFormData = (): FormData => ({
  name: '',
  type: ArtifactTypeEnum.model,
  description: '',
  file: null,
  tags: [],
})
const initialFormData: FormData = makeInitialFormData()

const ARTIFACT_TYPE_OPTIONS = [
  { label: 'Model', value: ArtifactTypeEnum.model, disabled: false },
  { label: 'Dataset', value: ArtifactTypeEnum.dataset, disabled: false },
  { label: 'Experiment', value: ArtifactTypeEnum.experiment, disabled: false },
  { label: 'Skill', value: ArtifactTypeEnum.skill, disabled: false },
]

const { upload, progress } = useArtifactUpload()
let uploadController: AbortController | null = null
const { getTagsByQuery, loadTags } = useArtifactsTags()
const toast = useToast()
const route = useRoute()
const collectionsStore = useCollectionsStore()

const visible = defineModel<boolean>('visible')
const loading = ref(false)
const formData = ref<FormData>(initialFormData)
const fileError = ref(false)
const autocompleteItems = ref<string[]>([])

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
  const file = formData.value.file
  if (!file) return {}
  return {
    name: file.name,
    size: file.size,
  }
})

const fileInputAcceptText = computed(() => {
  if (formData.value.type === ArtifactTypeEnum.model) {
    return 'Accepts .luml, .dfs, .fnnx, .pyfnx file type'
  } else if (formData.value.type === ArtifactTypeEnum.experiment) {
    return 'Accepts .luml, .fnnx, .pyfnx, .tar file type'
  } else if (formData.value.type === ArtifactTypeEnum.dataset) {
    return 'Accepts .tar file type'
  } else if (formData.value.type === ArtifactTypeEnum.skill) {
    return 'Accepts a .luml skill artifact'
  } else return ''
})

function searchTags(event: AutoCompleteCompleteEvent) {
  autocompleteItems.value = getTagsByQuery(event.query)
}

function checkFileSize(size: number) {
  return size < 524288000
}

function onSelectFile(event: File) {
  fileError.value = false
  const isFileNameCorrect = isCorrectFileName(event.name)
  const isCorrectFileFormat = checkFileFormat(event.name)
  const fileSizeCorrect = checkFileSize(event.size)
  if (isCorrectFileFormat && isFileNameCorrect && fileSizeCorrect) {
    formData.value.file = event
  } else {
    fileError.value = true
    if (!isFileNameCorrect) toast.add(simpleErrorToast('Incorrect file name'))
  }
}

function checkFileFormat(fileName: string) {
  if (formData.value.type === ArtifactTypeEnum.model) {
    return isModelFile(fileName)
  } else if (formData.value.type === ArtifactTypeEnum.experiment) {
    return isExperimentFile(fileName)
  } else if (formData.value.type === ArtifactTypeEnum.dataset) {
    return isDatasetFile(fileName)
  } else if (formData.value.type === ArtifactTypeEnum.skill) {
    return isSkillFile(fileName)
  }
  return false
}

function onRemoveFile() {
  fileError.value = false
  formData.value.file = null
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

async function onSubmit({ valid }: FormSubmitEvent) {
  if (!valid || !formData.value.file || loading.value) return

  const controller = new AbortController()
  uploadController = controller
  const name = formData.value.name
  loading.value = true

  try {
    await upload(
      formData.value.file,
      formData.value.name,
      formData.value.type,
      formData.value.description,
      formData.value.tags,
      undefined,
      controller.signal,
    )
    toast.add({
      severity: 'success',
      summary: 'Success',
      detail: `${name} has been added to the collection successfully.<br><a href="#" class="toast-action-link" data-route="orbit-collections" data-params="{}">Go to Collections</a>`,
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
}

function reset() {
  uploadController?.abort()
  uploadController = null
  loading.value = false
  progress.value = null
  formData.value = makeInitialFormData()
  formData.value.type = getInitialArtifactType()
  autocompleteItems.value = []
  resetFile()
}

function resetFile() {
  formData.value.file = null
  fileError.value = false
}

async function initTags() {
  try {
    loadTags(
      String(route.params.organizationId),
      String(route.params.id),
      String(route.params.collectionId),
    )
  } catch (e: unknown) {
    const message = getErrorMessage(e, 'Failed to load tags')
    toast.add(simpleErrorToast(message))
  }
}

onBeforeMount(() => {
  formData.value.type = getInitialArtifactType()
})

onBeforeUnmount(() => uploadController?.abort())

watch(
  visible,
  (val) => {
    if (val) initTags()
    else reset()
  },
  { flush: 'sync' },
)

watch(() => formData.value.type, resetFile)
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
