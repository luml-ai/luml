<template>
  <div class="field">
    <label for="collectionId" class="label required">Collection</label>
    <LuiSelect
      v-model="modelValue"
      id="collectionId"
      name="collectionId"
      placeholder="Select collection"
      fluid
      :options="options"
      :disabled="disabled"
      :item-size="options.length >= 10 ? 38 : undefined"
      :loading="isLoading"
      @load-more="getNextPage"
    >
      <template #header>
        <div class="dropdown-title">Available collection</div>
      </template>
    </LuiSelect>
  </div>
</template>

<script setup lang="ts">
import { useCollectionsList } from '@/hooks/useCollectionsList'
import { LuiSelect, useToast } from '@luml/lui'
import { useCollectionsStore } from '@/stores/collections'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'
import { computed, watch } from 'vue'
import { OrbitCollectionTypeEnum } from '@/lib/api/orbit-collections/interfaces'

type Props = {
  disabled: boolean
  organizationId: string
  orbitId: string
  initialCollectionId?: string
}

const COLLECTION_TYPES = [OrbitCollectionTypeEnum.mixed, OrbitCollectionTypeEnum.model]

const props = defineProps<Props>()

const collectionsStore = useCollectionsStore()
const toast = useToast()
const {
  setRequestInfo,
  getInitialPage,
  collectionsList,
  reset,
  isLoading,
  getNextPage,
  addCollectionsToList,
} = useCollectionsList(20, false, COLLECTION_TYPES)

const options = computed(() =>
  collectionsList.value.map(({ name, id }) => ({ label: name, value: id })),
)

const modelValue = defineModel<string | null>('modelValue')

async function addInitialCollectionToList(collectionId: string) {
  try {
    const collection = await collectionsStore.getCollection(collectionId)
    addCollectionsToList([collection])
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load the selected collection')))
  }
}

async function onRequestInfoChange() {
  try {
    reset()
    if (props.initialCollectionId) {
      await addInitialCollectionToList(props.initialCollectionId)
    }
    setRequestInfo({
      organizationId: props.organizationId,
      orbitId: props.orbitId,
    })
    await getInitialPage()
  } catch (e) {
    const message = getErrorMessage(e, 'Failed to load collections')
    toast.add(simpleErrorToast(message))
  }
}

watch(() => [props.organizationId, props.orbitId], onRequestInfoChange, {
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
