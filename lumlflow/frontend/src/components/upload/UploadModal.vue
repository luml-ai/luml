<template>
  <LuiDialog v-model:visible="visible" class="w-[500px]!" draggable>
    <template #header><span class="uppercase">upload to LUML</span></template>
    <form id="upload-form" class="flex flex-col gap-3" novalidate @submit="onSubmit">
      <LuiField v-if="!publish && hasModels" v-slot="{ field }" name="type">
        <LuiSegmentedControl
          v-bind="field"
          :options="selectTypeOptions"
          joined
          aria-label="Upload type"
        />
      </LuiField>
      <p
        v-if="!publish && modelsKnown && !hasModels"
        class="text-sm text-muted-color"
        data-testid="upload-experiment-only"
      >
        This experiment has no models, so only the experiment is uploaded.
      </p>
      <LuiField v-slot="{ field }" name="organization">
        <label :for="field.id" class="required">Organization</label>
        <LuiSelect
          v-bind="field"
          :options="organizations"
          :loading="organizationsLoading"
          placeholder="Select organization"
          fluid
        />
      </LuiField>
      <LuiField v-slot="{ field }" name="orbit">
        <label :for="field.id" class="required">Orbit</label>
        <LuiSelect
          v-bind="field"
          :options="orbits"
          :loading="orbitsLoading"
          :disabled="!values.organization"
          :placeholder="values.organization ? 'Select orbit' : 'Select organization first'"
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
        </LuiSelect>
      </LuiField>
      <CollectionField
        :organization-id="values.organization"
        :orbit-id="values.orbit"
        :required-kinds="requiredKinds"
        @change-collection="existingTags = $event?.tags ?? []"
      />
      <LuiField v-slot="{ field }" name="name">
        <label :for="field.id" class="required">Name</label>
        <LuiInput v-bind="field" placeholder="Enter name" fluid />
      </LuiField>
      <LuiField v-slot="{ field }" name="description" label="Description">
        <LuiTextarea
          v-bind="field"
          placeholder="Enter description"
          fluid
          class="h-24 resize-none"
        />
      </LuiField>
      <LuiField v-slot="{ field }" name="tags" label="Tags">
        <LuiTagsInput v-bind="field" :items="existingTags" placeholder="Type to add tags" />
      </LuiField>
      <LuiField
        v-if="!publish && values.type === UploadTypeEnum.MODEL"
        v-slot="{ field }"
        name="embedExperiment"
        label="Embed experiment into model"
        class="flex-row! items-center"
      >
        <LuiSwitch v-bind="field" />
      </LuiField>
    </form>
    <template #footer>
      <div class="flex flex-col gap-4 w-full">
        <LuiButton
          type="submit"
          form="upload-form"
          label="Export"
          fluid
          rounded
          :loading="uploadLoading"
        />
        <LuiProgressBar v-if="progress != null" :value="progress" class="rounded-full!" />
      </div>
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { UploadTypeEnum, type UploadModalProps } from './upload.interface'
import {
  type Choice,
  LuiButton,
  LuiDialog,
  LuiField,
  LuiInput,
  LuiProgressBar,
  LuiSegmentedControl,
  LuiSelect,
  LuiSwitch,
  LuiTagsInput,
  LuiTextarea,
  useToast,
} from '@luml/lui'
import { computed, ref, watch } from 'vue'
import { useForm } from 'vee-validate'
import { uploadSchema, selectTypeOptions } from './data'
import { errorToast, successToast } from '@/toasts'
import { apiService } from '@/api/api.service'
import { describeUploaded, useUpload } from '@/hooks/useUpload'
import CollectionField from './CollectionField.vue'
import { requiredArtifactKinds, type ArtifactKind } from './collectionTypes'
import type { Model } from '@/store/experiments/experiments.interface'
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

const initialValues = {
  type: props.publish ? UploadTypeEnum.MODEL : UploadTypeEnum.AUTO,
  organization: null,
  orbit: null,
  collection: null,
  name: props.defaultName ?? '',
  description: '',
  tags: [],
  embedExperiment: true,
}

const { handleSubmit, values, setFieldValue, resetForm } = useForm({
  validationSchema: uploadSchema,
  initialValues,
  keepValuesOnUnmount: true,
})

const visible = defineModel<boolean>('visible', { default: false })

const organizations = ref<Choice[]>([])
const organizationsLoading = ref<boolean>(false)

const orbits = ref<Choice[]>([])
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

const requiredKinds = computed<ArtifactKind[]>(() =>
  props.publish
    ? [props.artifactKind ?? 'model']
    : requiredArtifactKinds(values.type, modelCount.value),
)

async function getOrganizations() {
  try {
    organizationsLoading.value = true
    const items = await authStore.withApiKey(() => apiService.getLumlOrganizations())
    organizations.value = items.map(({ name, id }) => ({ label: name, value: id }))
  } catch (error) {
    loadFailed(error)
  } finally {
    organizationsLoading.value = false
  }
}

async function getOrbits(organizationId: string) {
  try {
    orbitsLoading.value = true
    const items = await authStore.withApiKey(() => apiService.getLumlOrbits(organizationId))
    if (values.organization === organizationId) {
      orbits.value = items.map(({ name, id }) => ({ label: name, value: id }))
    }
  } catch (error) {
    loadFailed(error)
  } finally {
    orbitsLoading.value = false
  }
}

const onSubmit = handleSubmit((data) => {
  if (!data.organization || !data.orbit || !data.collection) return
  const target = {
    organization_id: data.organization,
    orbit_id: data.orbit,
    collection_id: data.collection,
    artifact: { name: data.name, description: data.description, tags: data.tags },
  }
  const { publish, publishExperiment, experimentId } = props
  if (publish) return startUpload(() => publish(target))

  const options = {
    upload_type: hasModels.value ? data.type : UploadTypeEnum.EXPERIMENT,
    embed_experiment: data.embedExperiment,
  }
  if (publishExperiment) return startUpload(() => publishExperiment(target, options))
  if (experimentId) {
    return startUpload(() =>
      apiService.uploadArtifact({ ...target, ...options, experiment_id: experimentId }),
    )
  }
})

watch(
  visible,
  async (value) => {
    if (value) {
      resetForm({ values: { ...initialValues, name: props.defaultName ?? '' } })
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
      await getOrganizations()
    } else {
      organizations.value = []
      existingTags.value = []
      setFieldValue('organization', null, false)
    }
  },
  { immediate: true },
)

watch(
  () => values.organization,
  async (value) => {
    orbits.value = []
    setFieldValue('orbit', null, false)
    if (value) await getOrbits(value)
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
