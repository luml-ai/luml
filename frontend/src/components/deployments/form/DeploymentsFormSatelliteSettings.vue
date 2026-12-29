<template>
  <div class="column">
    <h4 class="column-title">Satellite</h4>
    <div class="fields">
      <div class="field">
        <label for="satelliteId" class="label required">Satellite</label>
        <LuiSelect
          v-model="satelliteId"
          id="satelliteId"
          name="satelliteId"
          placeholder="Select satellite"
          fluid
          :options="satellitesOptions"
          :disabled="!selectedModel"
        >
          <template #option="{ option }">
            <div class="option">
              <div class="option-text">
                {{ option.label }}
              </div>
              <div class="option-icons">
                <Rocket :size="16" color="var(--p-icon-muted-color)"></Rocket>
              </div>
              <div v-if="compatibilityErrors.get(option.value)" class="option-message">
                <Info :size="12" class="option-message-icon" />
                {{ compatibilityErrors.get(option.value) }}
              </div>
            </div>
          </template>
        </LuiSelect>
      </div>
      <div v-if="showMonitoringField" class="monitoring-field">
        <div class="monitoring-header">
          <label for="monitoringEnabled" class="label">Live monitoring</label>
          <LuiSwitch
            v-model="monitoringEnabled"
            id="monitoringEnabled"
            name="monitoringEnabled"
            data-testid="create-monitoring-toggle"
          />
        </div>
        <p
          v-if="satelliteSupportsMonitoring"
          class="monitoring-hint"
          data-testid="monitoring-sections-hint"
        >
          Monitoring sections: {{ monitoringHint.sectionLabels.join(', ') }}.
        </p>
        <p
          v-if="satelliteSupportsMonitoring && monitoringHint.recommendRepack"
          class="monitoring-hint"
          data-testid="monitoring-repack-hint"
        >
          Repack this model with reference data to enable data quality and drift monitoring.
        </p>
        <p v-if="monitoringEnabled && !satelliteSupportsMonitoring" class="monitoring-warning">
          <Info :size="12" class="option-message-icon" />
          The selected satellite does not report the monitoring capability, so the dashboard stays
          unavailable until it does.
        </p>
      </div>
      <div v-if="fields?.length" class="custom-variables">
        <div class="custom-variables__content">
          <LuiField
            v-slot="{ field: binding }"
            v-for="(field, index) in fields"
            :key="field.key"
            :name="`satelliteFields[${index}].value`"
            class="field"
          >
            <label :for="binding.id" class="label" :class="{ required: field.required }">{{
              field.label
            }}</label>
            <template v-if="field.type === SatelliteFieldTypeEnum.boolean">
              <LuiToggleButton v-bind="binding" size="small" @update:model-value="updateFields">{{
                binding.modelValue ? 'Yes' : 'No'
              }}</LuiToggleButton>
            </template>
            <template v-else-if="field.type === SatelliteFieldTypeEnum.dropdown">
              <LuiSelect
                v-bind="binding"
                :options="field.values || []"
                :required="field.required"
                size="small"
                placeholder="Select value"
                @update:model-value="updateFields"
              ></LuiSelect>
            </template>
            <template v-else-if="field.type === SatelliteFieldTypeEnum.number">
              <LuiNumberInput
                v-bind="binding"
                placeholder="Enter value"
                size="small"
                :required="field.required"
                @update:model-value="updateFields"
              ></LuiNumberInput>
            </template>
            <template v-else>
              <LuiInput
                v-bind="binding"
                placeholder="Enter value"
                size="small"
                :required="field.required"
                @update:model-value="updateFields"
              ></LuiInput>
            </template>
          </LuiField>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { SatelliteFieldInfo } from '../deployments.interfaces'
import type { ModelArtifact } from '@/lib/api/artifacts/interfaces'
import {
  SatelliteFieldTypeEnum,
  type MonitoringFeature,
  type SatelliteField,
} from '@/lib/api/satellites/interfaces'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'
import { useSatellitesStore } from '@/stores/satellites'
import {
  LuiField,
  LuiSelect,
  useToast,
  LuiInput,
  LuiNumberInput,
  LuiToggleButton,
  LuiSwitch,
} from '@luml/lui'
import { computed, nextTick, onBeforeMount, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Rocket, Info } from '@lucide/vue'
import { useSatelliteFields } from '@/hooks/satellites/useSatelliteFields'
import { watch } from 'vue'
import { getMonitoringHint } from '../monitoring-hint'

type Props = {
  selectedModel: ModelArtifact | null
}

const props = defineProps<Props>()

const satellitesStore = useSatellitesStore()
const route = useRoute()
const toast = useToast()
const { fields: fieldsForShowing, setFields } = useSatelliteFields()

const satelliteId = defineModel<string | null>('satelliteId')
const fields = defineModel<SatelliteFieldInfo[]>('fields')
const monitoringEnabled = defineModel<boolean>('monitoringEnabled')

const ignoreWatch = ref(false)

const selectedSatellite = computed(() => {
  if (!satelliteId.value) return null
  return satellitesStore.satellitesList.find(({ id }) => id === satelliteId.value) ?? null
})

const satelliteSupportsMonitoring = computed(() => {
  return selectedSatellite.value?.present_capabilities.includes('monitoring') ?? false
})

const showMonitoringField = computed(
  () =>
    Boolean(satelliteId.value) && (satelliteSupportsMonitoring.value || !!monitoringEnabled.value),
)

const monitoringHint = computed(() => {
  const features = satelliteSupportsMonitoring.value
    ? (selectedSatellite.value?.capabilities.monitoring?.features ?? [])
    : []
  return getMonitoringHint(
    props.selectedModel?.manifest.producer_tags ?? [],
    features as MonitoringFeature[],
  )
})

watch(satelliteId, () => {
  if (!satelliteSupportsMonitoring.value) monitoringEnabled.value = false
})

const filteredSatellites = computed(() => {
  const model = props.selectedModel
  if (!model) return []
  return satellitesStore.satellitesList.filter((satellite) =>
    satellite.present_capabilities.includes('deploy'),
  )
})

const satellitesOptions = computed(() => {
  const model = props.selectedModel
  if (!model) return []
  return filteredSatellites.value
    .map((satellite) => {
      const variantValid = !!satellite.capabilities.deploy?.supported_variants?.includes(
        model.manifest.variant,
      )
      const supportedTagsEmpty = !satellite.capabilities.deploy?.supported_tags_combinations
      const tagsSupported = !!satellite.capabilities.deploy?.supported_tags_combinations?.find(
        (combination) => {
          return combination.every((tag) => model.manifest.producer_tags.includes(tag))
        },
      )
      const tagsValid = supportedTagsEmpty || tagsSupported
      return {
        label: satellite.name,
        value: satellite.id,
        group: variantValid && tagsValid ? 'Available satellites' : 'Incompatible satellites',
        disabled: !variantValid || !tagsValid,
        errorMessage: getSatelliteErrorMessage(variantValid, tagsValid),
      }
    })
    .sort((a, b) => Number(a.disabled) - Number(b.disabled))
})

const compatibilityErrors = computed(
  () =>
    new Map<string | number, string | null>(
      satellitesOptions.value.map(({ value, errorMessage }) => [value, errorMessage]),
    ),
)

function getSatelliteErrorMessage(variantValid: boolean, tagsValid: boolean) {
  if (!variantValid) return 'The satellite does not support this model variant'
  if (!tagsValid)
    return 'The model does not contain a combination of tags required by the satellite'
  return null
}

async function getSatellites() {
  try {
    const organizationIdParam = route.params.organizationId
    const orbitIdParam = route.params.id

    const organizationId =
      typeof organizationIdParam === 'string' ? organizationIdParam : organizationIdParam[0]

    const orbitId = typeof orbitIdParam === 'string' ? orbitIdParam : orbitIdParam[0]

    const list = await satellitesStore.loadSatellites(organizationId, orbitId)
    satellitesStore.setList(list)
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load satellites')))
  }
}

function updateFields() {
  const satellite =
    satellitesStore.satellitesList.find((satellite) => satellite.id === satelliteId.value) || null
  setFields(
    satellite,
    props.selectedModel,
    fields.value?.reduce(
      (acc, field) => {
        acc[field.key] = field.value
        return acc
      },
      {} as Record<string, unknown>,
    ) || {},
  )
}

function getFieldInfo(data: SatelliteField) {
  return {
    key: data.name,
    value: data.default ?? null,
    label: data.name,
    required: data.required,
    validators: data.validators,
    values: data.values,
    type: data.type,
  }
}

function removeOldFields(currentFields: string[]) {
  const updatedFields = fields.value?.filter((field) => {
    return currentFields.includes(field.key)
  })
  fields.value = updatedFields
}

function addNewFields(newFields: SatelliteField[]) {
  const notExistingFields = newFields.filter((field) => {
    return !fields.value?.some((f) => f.key === field.name)
  })
  fields.value = [...(fields.value || []), ...notExistingFields.map(getFieldInfo)]
}

watch(
  [() => props.selectedModel, () => satelliteId.value, () => fields.value],
  (values, prevValues) => {
    const isModelChanged = values[0] !== prevValues[0]
    const isSatelliteChanged = values[1] !== prevValues[1]
    const isFieldsChanged = JSON.stringify(values[2]) !== JSON.stringify(prevValues[2])
    const someDataChanged = isModelChanged || isSatelliteChanged || isFieldsChanged
    if (ignoreWatch.value || !someDataChanged) return
    updateFields()
  },
  { deep: true },
)

watch(fieldsForShowing, (newFields) => {
  ignoreWatch.value = true
  removeOldFields(newFields.map((field) => field.name))
  nextTick(() => {
    addNewFields(newFields)
    ignoreWatch.value = false
  })
})

onBeforeMount(() => {
  getSatellites()
})
</script>

<style scoped>
.column {
  padding: 20px;
  overflow-y: auto;
  height: 100%;
}

.column-title {
  font-weight: 500;
  margin-bottom: 20px;
}

.fields {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.custom-variables {
  padding: 12px;
  border-radius: var(--p-border-radius-lg);
  background-color: var(--p-badge-secondary-background);
}

.monitoring-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.monitoring-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.monitoring-hint {
  font-size: 12px;
  line-height: 1.5;
  color: var(--p-button-text-secondary-color);
  margin: 0;
}

.monitoring-warning {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  font-size: 12px;
  line-height: 1.5;
  margin: 0;
}

.custom-variables .label {
  font-size: 12px;
}

.custom-variables__content {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.dropdown-title {
  padding: 12px 16px 8px;
  font-size: 14px;
  font-weight: var(--p-select-option-group-font-weight);
  color: var(--p-select-option-group-color);
}

.option {
  width: 100%;
  display: grid;
  grid-template-columns: 1fr auto;
  align-items: center;
  column-gap: 15px;
}

.option-icons {
  flex: 0 0 auto;
  display: flex;
  gap: 6px;
}

.option-message {
  grid-column: span 2;
  font-size: 12px;
  display: flex;
  align-items: center;
  gap: 4px;
  padding-top: 2px;
}

.option-message-icon {
  flex: 0 0 auto;
}
</style>
