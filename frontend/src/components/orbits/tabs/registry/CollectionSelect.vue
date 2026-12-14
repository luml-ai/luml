<template>
  <div class="field">
    <label :for="controlId" class="label" :class="{ required: required }">Collection</label>
    <LuiSelect
      v-model="modelValue"
      :id="controlId"
      :name="name"
      placeholder="Select collection"
      fluid
      :options="options"
      :disabled="disabled"
      :item-size="options.length >= 10 ? 109 : undefined"
      @load-more="onLazyLoad({ first: 0, last: options.length })"
    >
      <template #option="{ option }">
        <CollectionCardSmall v-bind="cardProps.get(String(option.value))!" />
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
import CollectionCardSmall from './CollectionCardSmall.vue'

type Props = {
  controlId?: string
  required?: boolean
  name?: string
  disabled: boolean
  organizationId: string
  orbitId: string
  initialCollectionId?: string
  types?: OrbitCollectionTypeEnum[]
}

const props = withDefaults(defineProps<Props>(), {
  controlId: 'collection',
  required: false,
  name: 'collection',
})

const collectionsStore = useCollectionsStore()
const toast = useToast()
const { setRequestInfo, getInitialPage, collectionsList, reset, onLazyLoad, addCollectionsToList } =
  useCollectionsList(20, false, props.types)

const options = computed(() =>
  collectionsList.value.map((collection) => ({ label: collection.name, value: collection.id })),
)

const cardProps = computed(
  () =>
    new Map(
      collectionsList.value.map((collection) => [
        collection.id,
        {
          name: collection.name,
          id: collection.id,
          createdAt: String(collection.created_at),
          updatedAt: collection.updated_at ? String(collection.updated_at) : null,
          type: collection.type,
          totalArtifacts: collection.total_artifacts,
        },
      ]),
    ),
)
const modelValue = defineModel<string | null>()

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
</style>
