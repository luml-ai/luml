<template>
  <LuiDialog
    v-model:visible="open"
    @after-hide="visible = false"
    flush
    :closable="false"
    style="
      width: calc(100vw - 32px);
      height: calc(100dvh - 128px);
      top: calc(50% + 24px);
      --p-dialog-header-padding: 16px;
    "
  >
    <template #header>
      <div class="header-content">
        <span style="font-size: 20px; text-transform: uppercase">Create deployment</span>
        <div class="buttons">
          <LuiButton
            form="createDeploymentForm"
            label="Deploy"
            :disabled="!isFormValid"
            :loading="loading"
            type="submit"
          ></LuiButton>
          <LuiButton label="Cancel" severity="secondary" @click="onCancel"></LuiButton>
        </div>
      </div>
    </template>
    <template #default>
      <form id="createDeploymentForm" class="content" novalidate @submit="onSubmit">
        <DeploymentsFormBasicsSettings />
        <DeploymentsFormModelSettings
          :initial-collection-id="initialCollectionId"
          :initial-model-id="initialModelId"
          v-model:collection-id="collectionId"
          v-model:model-id="modelId"
          v-model:secret-dynamic-attributes="secretDynamicAttributes"
          v-model:dynamic-attributes="dynamicAttributes"
          v-model:secret-envs="secretEnvs"
          v-model:not-secret-envs="notSecretEnvs"
          v-model:custom-variables="customVariables"
          @model-changed="onModelChanged"
        ></DeploymentsFormModelSettings>
        <DeploymentsFormSatelliteSettings
          :selected-model="selectedModel"
          v-model:satellite-id="satelliteId"
          v-model:fields="satelliteFields"
          v-model:monitoring-enabled="monitoringEnabled"
        ></DeploymentsFormSatelliteSettings>
      </form>
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import type { CreateDeploymentForm, FieldInfo } from '../deployments.interfaces'
import type { CreateDeploymentPayload } from '@/lib/api/deployments/interfaces'
import type { ModelArtifact } from '@/lib/api/artifacts/interfaces'
import { MonitoringMode } from '@/lib/api/deployments/interfaces'
import { LuiDialog, LuiButton, useToast } from '@luml/lui'
import { useForm } from 'vee-validate'
import { useRouter } from 'vue-router'
import { getInitialFormData } from '../deployments.const'
import { computed, ref, watch } from 'vue'
import { createDeploymentResolver } from '@/utils/forms/resolvers'
import { getErrorMessage } from '@/helpers/helpers'
import { useCollectionsStore } from '@/stores/collections'
import { useDeploymentsStore } from '@/stores/deployments'
import { simpleErrorToast } from '@/constants/toasts'
import DeploymentsFormBasicsSettings from '../form/DeploymentsFormBasicsSettings.vue'
import DeploymentsFormModelSettings from '../form/model-settings/DeploymentsFormModelSettings.vue'
import DeploymentsFormSatelliteSettings from '../form/DeploymentsFormSatelliteSettings.vue'

type Props = {
  initialCollectionId?: string
  initialModelId?: string
}

const props = defineProps<Props>()

const collectionsStore = useCollectionsStore()
const deploymentsStore = useDeploymentsStore()
const toast = useToast()

const visible = defineModel<boolean>('visible')
const open = ref(visible.value)
watch(visible, (value) => {
  open.value = value
})

const router = useRouter()
const loading = ref(false)
const selectedModel = ref<ModelArtifact | null>(null)
const formData = computed((): CreateDeploymentForm => values)
const { defineField, handleSubmit, values, meta } = useForm<CreateDeploymentForm>({
  initialValues: getInitialFormData(props.initialCollectionId, props.initialModelId),
  validationSchema: createDeploymentResolver(formData),
  keepValuesOnUnmount: true,
})

const [collectionId] = defineField('collectionId')
const [modelId] = defineField('modelId')
const [secretDynamicAttributes] = defineField('secretDynamicAttributes')
const [dynamicAttributes] = defineField('dynamicAttributes')
const [secretEnvs] = defineField('secretEnvs')
const [notSecretEnvs] = defineField('notSecretEnvs')
const [customVariables] = defineField('customVariables')
const [satelliteId] = defineField('satelliteId')
const [satelliteFields] = defineField('satelliteFields')
const [monitoringEnabled] = defineField('monitoringEnabled')

const hasValidSelection = computed(
  () => !!satelliteId.value && selectedModel.value?.id === modelId.value,
)

const isFormValid = computed(() => meta.value.valid && hasValidSelection.value)

watch(modelId, () => {
  selectedModel.value = null
  satelliteId.value = ''
  satelliteFields.value = []
  monitoringEnabled.value = false
})

function onCancel() {
  open.value = false
}

const onSubmit = handleSubmit(async () => {
  if (!hasValidSelection.value || loading.value) return
  const payload = getPayload(values)
  try {
    loading.value = true
    await deploymentsStore.createDeployment(
      collectionsStore.requestInfo.organizationId,
      collectionsStore.requestInfo.orbitId,
      payload,
    )
    open.value = false
    toast.add({
      severity: 'success',
      summary: 'Success',
      detail: `Deployment ${payload.name} was successfully created.`,
      action: {
        label: 'Go to Deployments',
        onClick: () => router.push({ name: 'orbit-deployments' }),
      },
      life: 5000,
    })
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create deployment')))
  } finally {
    loading.value = false
  }
})

function getPayload(form: CreateDeploymentForm): CreateDeploymentPayload {
  return {
    name: form.name,
    description: form.description,
    satellite_id: form.satelliteId,
    artifact_id: form.modelId,
    monitoring_mode: form.monitoringEnabled ? MonitoringMode.full : MonitoringMode.off,
    satellite_parameters: fieldsToRecord<string | number | boolean>(form.satelliteFields, (v) => v),
    dynamic_attributes_secrets: fieldsToRecord(form.secretDynamicAttributes, (v) => v),
    env_variables_secrets: fieldsToRecord<string>(form.secretEnvs, (v) => String(v)),
    env_variables: {
      ...fieldsToRecord(form.notSecretEnvs, (v) => String(v)),
      ...Object.fromEntries(
        form.customVariables
          .filter(({ key, value }) => key && value)
          .map(({ key, value }) => [key, String(value)]),
      ),
    },
    tags: form.tags,
  }
}

function fieldsToRecord<T extends string | number | boolean>(
  fields: FieldInfo<T>[],
  transform: (value: NonNullable<T>) => T,
): Record<string, T> {
  return fields.reduce(
    (acc, { key, value }) => {
      if (value === null) return acc
      acc[key] = transform(value as NonNullable<T>)
      return acc
    },
    {} as Record<string, T>,
  )
}

function onModelChanged(model: ModelArtifact | null) {
  selectedModel.value = model
}
</script>

<style scoped>
.buttons {
  display: flex;
  gap: 12px;
}

.content {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  height: 100%;
  overflow: hidden;
}

.header-content {
  display: flex;
  justify-content: space-between;
  align-items: center;
  width: calc(100vw - 66px);
}

@media (max-width: 992px) {
  .content {
    grid-template-columns: 1fr;
    height: auto;
    overflow: visible;
  }

  .header-content {
    flex-direction: column;
    gap: 12px;
    text-align: center;
  }
}
</style>
