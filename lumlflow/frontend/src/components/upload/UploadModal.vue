<template>
  <Dialog v-model:visible="visible" header="upload to LUML" modal :pt="DIALOG_PT">
    <Form
      id="upload-form"
      ref="formRef"
      v-slot="$form"
      :initial-values="initialValues"
      :resolver="resolver"
      class="flex flex-col gap-3"
      @submit="handleSubmit"
    >
      <!-- Hidden, not unmounted: the form validates every field it registers, so `type` must stay one. -->
      <SelectButton
        v-show="!publish && (hasModels || !!preview)"
        name="type"
        :options="hasModels ? selectTypeOptions : experimentOptions"
        option-label="label"
        option-value="value"
      />
      <p
        v-if="!publish && modelsKnown && !hasModels && !preview"
        class="text-sm text-muted-color"
        data-testid="upload-experiment-only"
      >
        This experiment has no models, so only the experiment is uploaded.
      </p>
      <FormField name="organization" class="flex flex-col gap-2">
        <label for="organization">
          Organization <span class="text-(--p-badge-warn-background)">*</span>
        </label>
        <Select
          :options="organizations"
          option-label="name"
          option-value="id"
          placeholder="Select organization"
          fluid
        />
      </FormField>
      <FormField name="orbit" class="flex flex-col gap-2">
        <label for="orbit"> Orbit <span class="text-(--p-badge-warn-background)">*</span> </label>
        <Select
          :options="orbits"
          option-label="name"
          option-value="id"
          :disabled="!$form['organization']?.value"
          :placeholder="$form['organization']?.value ? 'Select orbit' : 'Select organization first'"
          fluid
        >
          <template #empty>
            <div class="max-w-[423px] w-full">
              There are no orbits in this organization yet. Create your first orbit in
              <a
                target="_blank"
                :href="LUML_APP_URL"
                class="text-primary font-medium hover:underline"
              >
                LUML.
              </a>
            </div>
          </template>
        </Select>
      </FormField>
      <div v-if="preview" class="flex flex-col gap-2 text-sm">
        <label class="flex items-center justify-between gap-2">
          Also upload the experiments it was re-run from
          <ToggleSwitch
            v-model="includeAncestors"
            input-id="include-ancestors"
            :disabled="preview.items.length === 1 || uploadLoading"
          />
        </label>
        <p v-if="preview.missing" class="text-muted-color">
          {{ preview.missing }} is not in this tracker and cannot be uploaded.
        </p>
        <div v-if="shownItems.length" class="flex flex-col gap-1">
          <div v-for="(item, index) in shownItems" :key="index" class="flex justify-between gap-2">
            <span class="break-all">{{ item.name }}</span>
            <span class="whitespace-nowrap">{{
              item.uploaded ? 'Already uploaded' : getSizeText(item.size, ' ')
            }}</span>
          </div>
          <div class="flex justify-between font-medium">
            <span>Estimated total</span>
            <span>{{ getSizeText(totalSize, ' ') }}</span>
          </div>
        </div>
      </div>
      <CollectionField
        fieldName="collection"
        :organization-id="$form['organization']?.value"
        :orbit-id="$form['orbit']?.value"
        :form-ref="formRef"
        :required-kinds="requiredKinds"
        @change-collection="handleChangeCollection"
      />
      <FormField name="name" class="flex flex-col gap-2">
        <label for="name"> Name <span class="text-(--p-badge-warn-background)">*</span> </label>
        <InputText id="name" placeholder="Enter name" fluid />
      </FormField>
      <FormField name="description" class="flex flex-col gap-2">
        <label for="description"> Description </label>
        <Textarea id="description" placeholder="Enter description" fluid class="h-24 resize-none" />
      </FormField>
      <FormField name="tags" class="flex flex-col gap-2">
        <label for="tags">Tags</label>
        <UiTagsSelect id="tags" :items="existingTags" placeholder="Type to add tags" />
      </FormField>
      <FormField
        v-show="!publish && $form['type']?.value === UploadTypeEnum.MODEL"
        name="embedExperiment"
        class="flex items-center gap-2"
      >
        <label for="embedExperiment">Embed experiment into model</label>
        <ToggleSwitch id="embedExperiment" />
      </FormField>
    </Form>
    <template #footer>
      <div class="flex flex-col gap-4 w-full">
        <Button
          type="submit"
          form="upload-form"
          label="Export"
          fluid
          rounded
          :loading="uploadLoading"
          :disabled="previewLoading"
        />
        <ProgressBar
          v-if="progress !== null && progress !== undefined"
          :value="progress"
          class="rounded-full!"
        ></ProgressBar>
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import {
  UploadTypeEnum,
  type CollectionInfo,
  type OrbitInfo,
  type OrganizationInfo,
  type PublishTarget,
  type UploadArtifactPayload,
  type UploadModalProps,
  type UploadPreview,
} from './upload.interface'
import {
  Button,
  Dialog,
  SelectButton,
  Select,
  InputText,
  Textarea,
  ToggleSwitch,
  useToast,
  ProgressBar,
} from 'primevue'
import { computed, reactive, ref, watch } from 'vue'
import { FormField, Form, type FormInstance, type FormSubmitEvent } from '@primevue/forms'
import { DIALOG_PT, resolver, selectTypeOptions } from './data'
import { errorToast, successToast } from '@/toasts'
import { apiService } from '@/api/api.service'
import { describeUploaded, useUpload } from '@/hooks/useUpload'
import UiTagsSelect from '../ui/UiTagsSelect.vue'
import CollectionField from './CollectionField.vue'
import { requiredArtifactKinds, type ArtifactKind } from './collectionTypes'
import type { Model } from '@/store/experiments/experiments.interface'
import { getSizeText } from '@/helpers/string'
import { LUML_APP_URL } from '@/helpers/luml'
import { apiKeyReasonOf, isApiKeyDismissed, useAuthStore } from '@/store/auth'

const props = defineProps<UploadModalProps>()

const toast = useToast()
const authStore = useAuthStore()
const {
  progress,
  loading: uploadLoading,
  error,
  errorCode,
  complete,
  uploaded,
  follow,
} = useUpload()

/** The upload last started, so it can be sent again once a new LUML API key is saved. */
let lastUpload: (() => Promise<{ job_id: string }>) | null = null

function startUpload(start: () => Promise<{ job_id: string }>) {
  lastUpload = start
  return follow(start)
}

function loadFailed(error: unknown) {
  if (!isApiKeyDismissed(error)) toast.add(errorToast(error))
}

const initialValues = reactive({
  type: props.publish ? UploadTypeEnum.MODEL : UploadTypeEnum.AUTO,
  organization: null,
  orbit: null,
  collection: null,
  name: props.defaultName ?? '',
  description: '',
  tags: [],
  embedExperiment: true,
})

const formRef = ref<FormInstance>()

const visible = defineModel<boolean>('visible')

const organizations = ref<OrganizationInfo[]>([])
const organizationsLoading = ref<boolean>(false)

const orbits = ref<OrbitInfo[]>([])
const orbitsLoading = ref<boolean>(false)

const existingTags = ref<string[]>([])

const models = ref<Model[]>(props.models ?? [])
watch(
  () => props.models,
  (value) => {
    if (value) models.value = value
  },
)

const modelCount = computed(() => models.value.length || (props.modelCount ?? 0))
const hasModels = computed(() => modelCount.value > 0)
/** False while the experiment's models are still being fetched, so the note does not flash. */
const modelsKnown = ref<boolean>(!!props.models || !props.experimentId)

const preview = ref<UploadPreview | null>(null)
const previewLoading = ref(false)
const includeAncestors = ref(false)
const experimentOptions = selectTypeOptions.filter(
  (option) => option.value !== UploadTypeEnum.MODEL,
)
const shownItems = computed(() => {
  const items = preview.value?.items ?? []
  return includeAncestors.value ? items : items.slice(-1).filter((item) => !item.uploaded)
})
const totalSize = computed(() => shownItems.value.reduce((sum, item) => sum + item.size, 0))
const uploadType = computed<UploadTypeEnum>(
  () => formRef.value?.states.type?.value ?? UploadTypeEnum.AUTO,
)

const requiredKinds = computed<ArtifactKind[]>(() => {
  if (props.publish) return [props.artifactKind ?? 'model']
  const kinds = requiredArtifactKinds(uploadType.value, modelCount.value)
  if (!includeAncestors.value || !preview.value) return kinds
  return [...new Set([...kinds, ...preview.value.items.flatMap((item) => item.kinds)])]
})

const previewParams = computed(() => {
  const states = formRef.value?.states
  const orbit = states?.orbit?.value
  const organization = states?.organization?.value
  if (!visible.value || !props.experimentId || props.publish || !orbit || !organization) return null
  return {
    organization_id: organization,
    orbit_id: orbit,
    experiment_id: props.experimentId,
    upload_type: uploadType.value,
    embed_experiment: uploadType.value === UploadTypeEnum.MODEL && !!states?.embedExperiment?.value,
  }
})

watch([previewParams, error], async ([params], [previous], onCleanup) => {
  if (!error.value && previous === params) return
  let current = true
  onCleanup(() => {
    current = false
  })
  preview.value = null
  if (
    !params ||
    previous?.orbit_id !== params.orbit_id ||
    previous?.experiment_id !== params.experiment_id
  )
    includeAncestors.value = false
  previewLoading.value = !!params
  if (!params) return
  try {
    const outputModels =
      props.modelOutputSizes &&
      !models.value.length &&
      modelCount.value &&
      params.upload_type !== UploadTypeEnum.EXPERIMENT
    const request =
      outputModels && params.embed_experiment
        ? { ...params, upload_type: UploadTypeEnum.EXPERIMENT }
        : params
    const result = await authStore.withApiKey(() => apiService.previewUpload(request))
    const selected = result?.items.at(-1)
    if (current && selected && !selected.uploaded && outputModels && props.modelOutputSizes) {
      // Only the kernel has these models. Each gets the same snapshot at packaging time.
      const sizes = await props.modelOutputSizes()
      selected.kinds = requiredArtifactKinds(params.upload_type, sizes.length)
      const copies = sizes.length + Number(selected.kinds.includes('experiment'))
      selected.size = sizes.reduce((sum, size) => sum + size, selected.size * copies)
    }
    if (current) {
      preview.value = result
      if (!result || result.items.length === 1) includeAncestors.value = false
    }
  } catch (failure) {
    if (current) {
      includeAncestors.value = false
      loadFailed(failure)
    }
  } finally {
    if (current) previewLoading.value = false
  }
})

async function getOrganizations() {
  try {
    organizationsLoading.value = true
    organizations.value = await authStore.withApiKey(() => apiService.getLumlOrganizations())
  } catch (error) {
    loadFailed(error)
  } finally {
    organizationsLoading.value = false
  }
}

async function getOrbits(organizationId: string) {
  try {
    orbitsLoading.value = true
    orbits.value = await authStore.withApiKey(() => apiService.getLumlOrbits(organizationId))
  } catch (error) {
    loadFailed(error)
  } finally {
    orbitsLoading.value = false
  }
}

function handleChangeCollection(collection: CollectionInfo | undefined) {
  existingTags.value = collection?.tags || []
}

function publishTarget(event: FormSubmitEvent): PublishTarget {
  return {
    organization_id: event.values.organization,
    orbit_id: event.values.orbit,
    collection_id: event.values.collection,
    artifact: {
      name: event.values.name,
      description: event.values.description,
      tags: event.values.tags,
    },
  }
}

function handleSubmit(event: FormSubmitEvent) {
  if (!event.valid || previewLoading.value) return
  if (props.publish) {
    const publish = props.publish
    const target = publishTarget(event)
    startUpload(() => publish(target))
    return
  }
  if (props.publishExperiment) {
    const publishExperiment = props.publishExperiment
    const target = publishTarget(event)
    const options = {
      upload_type: uploadType.value,
      include_ancestors: includeAncestors.value,
      embed_experiment: event.values.embedExperiment,
    }
    startUpload(() => publishExperiment(target, options))
    return
  }
  const experimentId = props.experimentId
  if (!experimentId) return
  const payload: UploadArtifactPayload = {
    upload_type: uploadType.value,
    include_ancestors: includeAncestors.value,
    embed_experiment: event.values.embedExperiment,
    experiment_id: experimentId,
    organization_id: event.values.organization,
    orbit_id: event.values.orbit,
    collection_id: event.values.collection,
    artifact: {
      name: event.values.name,
      description: event.values.description,
      tags: event.values.tags,
    },
  }
  startUpload(() => apiService.uploadArtifact(payload))
}

watch(
  () => formRef.value?.states['organization']?.value,
  () => {
    formRef.value?.setFieldValue('orbit', null)
  },
)

watch(
  () => formRef.value?.states['orbit']?.value,
  () => {
    formRef.value?.setFieldValue('collection', null)
  },
)

watch(visible, async (value) => {
  if (value) {
    initialValues.name = props.defaultName ?? ''
    const experimentId = props.experimentId
    if (!props.models && experimentId) {
      modelsKnown.value = false
      try {
        models.value = await apiService.getExperimentModels(experimentId)
        modelsKnown.value = true
      } catch (error) {
        toast.add(errorToast(error))
      }
    } else {
      modelsKnown.value = true
    }
    if (props.defaultName) formRef.value?.setFieldValue('name', props.defaultName)
    await getOrganizations()
  } else {
    organizations.value = []
    formRef.value?.setFieldValue('organization', null)
  }
})

watch(
  () => formRef.value?.states['organization']?.value,
  async (value) => {
    if (value) {
      await getOrbits(value)
    } else {
      orbits.value = []
      formRef.value?.setFieldValue('orbit', null)
    }
  },
)

watch(error, async (value) => {
  if (!value) return
  const reason = apiKeyReasonOf(errorCode.value)
  if (!reason) {
    toast.add(errorToast(new Error(value)))
    return
  }
  const retry = lastUpload
  if ((await authStore.requestApiKey(reason)) && retry && visible.value) startUpload(retry)
})

watch(complete, (value) => {
  if (value) {
    toast.add(successToast(describeUploaded(uploaded.value)))
    visible.value = false
  }
})
</script>

<style scoped></style>
