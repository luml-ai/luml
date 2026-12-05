<template>
  <Dialog
    v-model:visible="visible"
    header="upload model to registry"
    modal
    :draggable="false"
    :pt="dialogPt"
  >
    <Form
      v-if="visible"
      :initial-values="formData"
      :resolver="modelUploadResolver"
      @submit="onSubmit"
    >
      <div class="inputs">
        <div class="field">
          <label for="orbit" class="label required">Orbit</label>
          <Select
            v-model="formData.orbit"
            input-id="orbit"
            name="orbit"
            placeholder="Select orbit"
            fluid
            :options="orbitsStore.orbitsList"
            option-label="name"
            option-value="id"
          />
        </div>
        <ArtifactUploadCollectionSelect
          v-model="formData.collection"
          :organization-id="organizationId"
          :orbit-id="formData.orbit"
        />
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
      <div v-if="loading" class="upload-section">
        <p class="upload-description">Model uploading</p>
        <ProgressBar
          :value="progress ?? undefined"
          :mode="progress === null ? 'indeterminate' : 'determinate'"
          aria-label="Model upload progress"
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
      <Button
        v-else
        type="submit"
        fluid
        rounded
        :disabled="!!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        >Upload</Button
      >
    </Form>
  </Dialog>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import type { AutoCompleteCompleteEvent, DialogPassThroughOptions } from 'primevue'
import type { Tasks } from '@/lib/data-processing/interfaces'
import { computed, onBeforeMount, onBeforeUnmount, ref, watch } from 'vue'
import { Form, type FormSubmitEvent } from '@primevue/forms'
import {
  Button,
  Select,
  Dialog,
  InputText,
  Textarea,
  AutoComplete,
  ProgressBar,
  useToast,
} from 'primevue'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { useArtifactsTags } from '@/hooks/useArtifactsTags'
import { useArtifactUpload } from '@/hooks/useArtifactUpload'
import { modelUploadResolver } from '@/utils/forms/resolvers'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import ArtifactUploadCollectionSelect from './ModelUploadCollectionSelect.vue'

type Props = {
  modelBlob: Blob
  currentTask?: Tasks | 'prompt_optimization'
  fileName?: string
}

const props = defineProps<Props>()

interface FormData {
  orbit: string | null
  collection: string | null
  name: string
  description: string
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

const visible = defineModel<boolean>('visible')
const organizationStore = useOrganizationStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
const { getTagsByQuery, loadTags } = useArtifactsTags()
const { upload, progress } = useArtifactUpload()
let uploadController: AbortController | null = null

const loading = ref(false)
const makeInitialFormData = (): FormData => ({
  orbit: null,
  collection: null,
  name: '',
  description: '',
  tags: [],
})
const formData = ref<FormData>(makeInitialFormData())
const autocompleteItems = ref<string[]>([])

const organizationId = computed(() => {
  if (!organizationStore.currentOrganization?.id) throw new Error('Current organization not found')
  return organizationStore.currentOrganization.id
})

async function getOrbitsList() {
  await orbitsStore.loadOrbitsList(organizationId.value)
}

function searchTags(event: AutoCompleteCompleteEvent) {
  autocompleteItems.value = getTagsByQuery(event.query)
}

async function onCollectionChange(collectionId: string | null) {
  if (collectionId) {
    if (!formData.value.orbit) throw new Error('Orbit was not found')
    await loadTags(organizationId.value, formData.value.orbit, collectionId)
  }
}

function getRequestInfo() {
  if (!formData.value.orbit) throw new Error('Orbit was not found')
  if (!formData.value.collection) throw new Error('Collection not found')

  return {
    organizationId: organizationId.value,
    orbitId: formData.value.orbit,
    collectionId: formData.value.collection,
  }
}

async function onSubmit({ valid }: FormSubmitEvent) {
  if (!valid || loading.value) return

  const controller = new AbortController()
  uploadController = controller
  const name = formData.value.name

  try {
    loading.value = true
    const timestamp = Date.now()
    const filename = props.fileName ? props.fileName : `${props.currentTask}_${timestamp}.luml`
    const file = new File([props.modelBlob], filename)
    const ids = getRequestInfo()
    await upload(
      file,
      formData.value.name,
      ArtifactTypeEnum.model,
      formData.value.description,
      [...formData.value.tags],
      ids,
      controller.signal,
    )
    toast.add(simpleSuccessToast(`${name} has been added to the collection successfully.`))
    if (!controller.signal.aborted) visible.value = false
  } catch (e: unknown) {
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
  autocompleteItems.value = []
}

onBeforeMount(async () => {
  await getOrbitsList()
})

onBeforeUnmount(() => uploadController?.abort())

watch(
  visible,
  (value) => {
    if (!value) reset()
  },
  { flush: 'sync' },
)

watch(() => formData.value.collection, onCollectionChange)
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

.upload-section {
  margin-bottom: 28px;
}

.upload-description {
  margin-bottom: 8px;
}
</style>
