<template>
  <LuiDialog v-model:visible="visible" style="width: 500px; --p-dialog-header-padding: 28px">
    <template #header
      ><span style="text-transform: uppercase">Create a new collection</span></template
    >
    <form novalidate @submit="onSubmit">
      <div class="inputs">
        <LuiField v-slot="{ field }" name="name" class="field">
          <label for="name" class="label required">Name</label>
          <LuiInput v-bind="field" id="name" placeholder="Name your collection" fluid />
        </LuiField>
        <LuiField v-slot="{ field }" name="type" class="field">
          <label for="type" class="label required">Type</label>
          <LuiSelect
            v-bind="field"
            compact
            :options="COLLECTION_TYPE_OPTIONS"
            placeholder="Select artifact types"
            id="type"
          />
        </LuiField>
        <LuiField v-slot="{ field }" name="description" class="field">
          <label for="description" class="label">Description</label>
          <LuiTextarea
            v-bind="field"
            id="description"
            placeholder="Describe your collection"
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
            :items="existingTags"
          />
        </LuiField>
      </div>

      <UiInfoBlock
        v-if="showDefaultOrbitInfo"
        title="A default Orbit will be created for this collection."
        text="The collection will be added to your Registry. Manage your Orbits in Organization settings."
        class="info-block"
      />

      <LuiButton type="submit" fluid rounded :loading="isSubmitting">Create</LuiButton>
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import {
  LuiDialog,
  LuiButton,
  LuiInput,
  LuiField,
  LuiSelect,
  LuiTagsInput,
  LuiTextarea,
  useToast,
} from '@luml/lui'
import { useForm } from 'vee-validate'
import { computed, watch } from 'vue'
import {
  OrbitCollectionTypeEnum,
  type OrbitCollection,
  type OrbitCollectionCreator,
} from '@/lib/api/orbit-collections/interfaces'
import { useCollectionsStore } from '@/stores/collections'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { collectionCreatorResolver } from '@/utils/forms/resolvers'
import { COLLECTION_TYPE_OPTIONS } from './collection.const'
import UiInfoBlock from '@/components/ui/UiInfoBlock.vue'

interface CollectionRequestInfo {
  organizationId: string
  orbitId: string
}

type Props = {
  organizationId?: string
  orbitId?: string
  showDefaultOrbitInfo?: boolean
  resolveRequestInfo?: () => Promise<CollectionRequestInfo>
  afterCreate?: (collection: OrbitCollection, requestInfo: CollectionRequestInfo) => Promise<void>
}

const props = defineProps<Props>()

const collectionsStore = useCollectionsStore()
const toast = useToast()

const visible = defineModel<boolean>('visible')

const { handleSubmit, values, resetForm, isSubmitting } = useForm<OrbitCollectionCreator>({
  validationSchema: collectionCreatorResolver,
  initialValues: {
    description: '',
    name: '',
    type: OrbitCollectionTypeEnum.model,
    tags: [],
  },
})

const existingTags = computed(() => {
  const tagsSet = collectionsStore.collectionsList.reduce((acc: Set<string>, item) => {
    item.tags?.forEach((tag) => {
      acc.add(tag)
    })
    return acc
  }, new Set<string>())
  return Array.from(tagsSet)
})

async function getRequestInfo(): Promise<CollectionRequestInfo | undefined> {
  if (props.resolveRequestInfo) return props.resolveRequestInfo()
  if (props.organizationId && props.orbitId) {
    return { organizationId: props.organizationId, orbitId: props.orbitId }
  }
}

const onSubmit = handleSubmit(async () => {
  try {
    const requestInfo = await getRequestInfo()
    const collection = await collectionsStore.createCollection({ ...values }, requestInfo)
    toast.add(simpleSuccessToast('Collection created'))
    if (props.afterCreate && requestInfo) await props.afterCreate(collection, requestInfo)
    visible.value = false
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create collection')))
  }
})

watch(visible, (open) => {
  if (open) resetForm()
})
</script>

<style scoped>
.inputs {
  margin-bottom: 28px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.info-block {
  margin-bottom: 28px;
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
</style>
