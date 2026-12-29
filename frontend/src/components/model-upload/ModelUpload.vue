<template>
  <LuiDialog v-model:visible="visible" style="width: 500px; --p-dialog-header-padding: 28px">
    <template #header
      ><span style="text-transform: uppercase">upload model to registry</span></template
    >
    <form novalidate @submit="onSubmit">
      <div class="inputs">
        <LuiField v-slot="{ field }" name="orbit" class="field">
          <label for="orbit" class="label required">Orbit</label>
          <LuiSelect
            v-bind="field"
            id="orbit"
            placeholder="Select orbit"
            fluid
            :options="orbitsStore.orbitsList.map(({ id, name }) => ({ value: id, label: name }))"
          />
        </LuiField>
        <LuiField name="collection" v-slot="{ field }"
          ><ArtifactUploadCollectionSelect
            v-bind="field"
            :organization-id="organizationId"
            :orbit-id="formData.orbit"
        /></LuiField>
        <LuiField v-slot="{ field }" name="name" class="field">
          <label for="name" class="label required">Name</label>
          <LuiInput v-bind="field" id="name" placeholder="Name your artifact" fluid />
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
      <div v-if="loading" class="upload-section">
        <p class="upload-description">Model uploading</p>
        <LuiProgressBar :value="progress" aria-label="Model upload progress" />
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
      <LuiButton
        v-else
        type="submit"
        fluid
        rounded
        :disabled="!!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        >Upload</LuiButton
      >
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import type { Tasks } from '@/lib/data-processing/interfaces'
import { computed, onBeforeMount, onBeforeUnmount, ref, watch } from 'vue'
import { useForm } from 'vee-validate'
import {
  LuiButton,
  LuiSelect,
  LuiDialog,
  LuiInput,
  LuiField,
  LuiTextarea,
  LuiTagsInput,
  LuiProgressBar,
  useToast,
} from '@luml/lui'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { useArtifactsTags } from '@/hooks/useArtifactsTags'
import { useArtifactUpload } from '@/hooks/useArtifactUpload'
import { modelUploadResolver } from '@/utils/forms/resolvers'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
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

const visible = defineModel<boolean>('visible')
const organizationStore = useOrganizationStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
const { tags, loadTags } = useArtifactsTags()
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
const {
  values: formData,
  handleSubmit,
  resetForm,
} = useForm<FormData>({
  keepValuesOnUnmount: true,
  validationSchema: modelUploadResolver,
  initialValues: makeInitialFormData(),
})

const organizationId = computed(() => {
  if (!organizationStore.currentOrganization?.id) throw new Error('Current organization not found')
  return organizationStore.currentOrganization.id
})

async function getOrbitsList() {
  await orbitsStore.loadOrbitsList(organizationId.value)
}

async function onCollectionChange(collectionId: string | null): Promise<void> {
  tags.value = []
  if (!collectionId || !formData.orbit) return
  try {
    await loadTags(organizationId.value, formData.orbit, collectionId)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to load tags')))
  }
}

function getRequestInfo() {
  if (!formData.orbit) throw new Error('Orbit was not found')
  if (!formData.collection) throw new Error('Collection not found')

  return {
    organizationId: organizationId.value,
    orbitId: formData.orbit,
    collectionId: formData.collection,
  }
}

const onSubmit = handleSubmit(async () => {
  if (loading.value) return

  const controller = new AbortController()
  uploadController = controller
  const name = formData.name

  try {
    loading.value = true
    const timestamp = Date.now()
    const filename = props.fileName ? props.fileName : `${props.currentTask}_${timestamp}.luml`
    const file = new File([props.modelBlob], filename)
    const ids = getRequestInfo()
    await upload(
      file,
      formData.name,
      ArtifactTypeEnum.model,
      formData.description,
      [...formData.tags],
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
})

function reset() {
  uploadController?.abort()
  uploadController = null
  loading.value = false
  progress.value = null
  resetForm()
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

watch(() => formData.collection, onCollectionChange)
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
