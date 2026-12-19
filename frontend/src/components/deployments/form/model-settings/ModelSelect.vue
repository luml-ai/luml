<template>
  <div class="field" style="margin-bottom: 12px">
    <label for="modelId" class="label required">Model</label>
    <LuiSelect
      v-model="modelValue"
      id="modelId"
      name="modelId"
      placeholder="Select model"
      fluid
      :options="options"
      :disabled="disabled"
      :item-size="options.length >= 10 ? 38 : undefined"
      :loading="isLoading"
      @load-more="getNextPage"
    >
      <template #header>
        <div class="dropdown-title">Available model</div>
      </template>
    </LuiSelect>
  </div>
</template>

<script setup lang="ts">
import { useArtifactsList } from '@/hooks/useArtifactsList'
import { LuiSelect, useToast } from '@luml/lui'
import { computed, watch } from 'vue'
import { useArtifactsStore } from '@/stores/artifacts'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'

type Props = {
  disabled: boolean
  organizationId: string
  orbitId: string
  collectionId: string | null
  initialModelId?: string
}

const ARTIFACT_TYPES = [ArtifactTypeEnum.model]

const { setRequestInfo, getInitialPage, list, reset, addItemsToList, isLoading, getNextPage } =
  useArtifactsList(20, false, ARTIFACT_TYPES)
const artifactsStore = useArtifactsStore()
const toast = useToast()

const options = computed(() => list.value.map(({ name, id }) => ({ label: name, value: id })))

const props = defineProps<Props>()

const modelValue = defineModel<string | null>('modelValue')

async function addInitialModelToList(modelId: string) {
  try {
    const model = await artifactsStore.getArtifact(modelId)
    addItemsToList([model])
    return model
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load the selected model')))
    return null
  }
}

async function onRequestInfoChange() {
  try {
    reset()
    const initialModel = props.initialModelId
      ? await addInitialModelToList(props.initialModelId)
      : null
    if (!props.collectionId) return
    setRequestInfo({
      organizationId: props.organizationId,
      orbitId: props.orbitId,
      collectionIds: [props.collectionId],
    })
    await getInitialPage()
    if (initialModel) addItemsToList([initialModel])
  } catch (e) {
    const message = getErrorMessage(e, 'Failed to load models')
    toast.add(simpleErrorToast(message))
  }
}

watch(() => [props.organizationId, props.orbitId, props.collectionId], onRequestInfoChange, {
  immediate: true,
  deep: true,
})
</script>

<style scoped>
.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.dropdown-title {
  padding: 12px 16px 8px;
  font-size: 14px;
  font-weight: var(--p-select-option-group-font-weight);
  color: var(--p-select-option-group-color);
}
</style>
