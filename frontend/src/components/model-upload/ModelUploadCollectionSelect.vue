<template>
  <div class="field">
    <label for="collection" class="label required">Collection</label>
    <LuiSelect
      v-bind="$attrs"
      v-model="modelValue"
      id="collection"
      name="collection"
      :placeholder="orbitId ? 'Select collection' : 'Select orbit first'"
      :disabled="!orbitId"
      fluid
      searchable
      :options="options"
      :item-size="options.length >= 10 ? 38 : undefined"
      @load-more="onLazyLoad({ first: 0, last: options.length })"
      @search="onFilter"
    >
      <template #footer>
        <div class="select-footer">
          <LuiButton
            label="Create new collection"
            variant="text"
            :disabled="!!organizationStore.readOnlyReason"
            v-tooltip.top="organizationStore.readOnlyReason"
            @click="collectionCreatorVisible = true"
          >
            <template #icon>
              <Plus :size="14" />
            </template>
          </LuiButton>
        </div>
      </template>
    </LuiSelect>
  </div>
  <CollectionCreator
    v-if="organizationId && orbitId"
    :organization-id="organizationId"
    :orbit-id="orbitId"
    v-model:visible="collectionCreatorVisible"
  ></CollectionCreator>
</template>

<script setup lang="ts">
import { LuiSelect, LuiButton, useToast } from '@luml/lui'
import { useCollectionsList } from '@/hooks/useCollectionsList'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'
import { watch, ref, computed } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { Plus } from '@lucide/vue'
import { OrbitCollectionTypeEnum } from '@/lib/api/orbit-collections/interfaces'
import { useOrganizationStore } from '@/stores/organization'
import CollectionCreator from '../orbits/tabs/registry/CollectionCreator.vue'

defineOptions({ inheritAttrs: false })

type Props = {
  organizationId: string
  orbitId: string | null
}

const COLLECTION_TYPES = [OrbitCollectionTypeEnum.model, OrbitCollectionTypeEnum.mixed]

const props = defineProps<Props>()

const modelValue = defineModel<string | null>('modelValue')

const toast = useToast()
const organizationStore = useOrganizationStore()
const { setRequestInfo, getInitialPage, collectionsList, reset, onLazyLoad, setSearchQuery } =
  useCollectionsList(20, false, COLLECTION_TYPES)

const collectionCreatorVisible = ref(false)

const options = computed(() =>
  collectionsList.value.map((collection) => ({ label: collection.name, value: collection.id })),
)

async function onRequestInfoChange() {
  try {
    reset()
    if (!props.orbitId) return
    setRequestInfo({
      organizationId: String(props.organizationId),
      orbitId: props.orbitId,
    })
    await getInitialPage()
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load collections')))
  }
}

const debouncedOnRequestInfoChange = useDebounceFn(onRequestInfoChange, 500)

function onFilter(query: string) {
  setSearchQuery(query)
  debouncedOnRequestInfoChange()
}

watch(
  () => props.orbitId,
  (orbitId, previousOrbitId) => {
    if (previousOrbitId !== undefined) modelValue.value = null
    setSearchQuery('')
    onRequestInfoChange()
  },
  { immediate: true },
)
</script>

<style scoped>
.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.label {
  align-self: flex-start;
  font-size: 14px;
}

.select-footer {
  margin: 0 12px;
  padding: 4px 0;
  border-top: 1px solid var(--p-divider-border-color);
}
</style>
