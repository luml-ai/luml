<template>
  <LuiField v-slot="{ field }" name="collection">
    <label :for="field.id" class="required">Collection</label>
    <LuiSelect
      v-bind="field"
      :options="options"
      :disabled="!orbitId"
      :placeholder="orbitId ? 'Select collection' : 'Select orbit first'"
      fluid
      :item-size="options.length >= 10 ? 35 : undefined"
      @load-more="getNextPage"
    >
      <template #empty>
        <div v-if="isLoading">Loading collections…</div>
        <div v-else class="max-w-[423px] w-full">
          <template v-if="collections.length">
            None of this orbit's collections take {{ kindsLine }}. One typed {{ kindsLine }} or
            mixed would; create it in
          </template>
          <template v-else>
            There are no collections in this orbit yet. Create your first collection in
          </template>
          <a target="_blank" :href="LUML_APP_URL" class="text-primary font-medium hover:underline">
            LUML.
          </a>
        </div>
      </template>
    </LuiSelect>
  </LuiField>
</template>

<script setup lang="ts">
import type { CollectionFieldProps, CollectionInfo, CollectionFieldEmits } from './upload.interface'
import type { GetLumlCollectionsParams } from '@/api/api.interface'
import { apiService } from '@/api/api.service'
import { usePagination } from '@/hooks/usePagination'
import { computed, watch } from 'vue'
import { LuiField, LuiSelect, useToast } from '@luml/lui'
import { useFieldValue, useSetFieldValue } from 'vee-validate'
import { collectionAccepts } from './collectionTypes'
import { LUML_APP_URL } from '@/helpers/luml'
import { errorToast } from '@/toasts'

const props = defineProps<CollectionFieldProps>()
const emit = defineEmits<CollectionFieldEmits>()
const toast = useToast()
const chosen = useFieldValue<string | null>('collection')
const setCollection = useSetFieldValue<string | null>('collection')

const {
  data: collections,
  getInitialPage,
  getParams,
  setParams,
  getNextPageCursor,
  getNextPage: loadNextPage,
  isLoading,
  reset,
} = usePagination<CollectionInfo, GetLumlCollectionsParams>(apiService.getLumlCollections)

const accepting = computed(() =>
  collections.value.filter((collection) => collectionAccepts(collection.type, props.requiredKinds)),
)
const options = computed(() => accepting.value.map(({ name, id }) => ({ label: name, value: id })))
const kindsLine = computed(() => props.requiredKinds.join(' + '))

let lastVisible = 0
async function getNextPage(): Promise<void> {
  lastVisible = options.value.length
  try {
    await loadNextPage()
  } catch (error) {
    toast.add(errorToast(error))
  }
}

// Filtered pages may be too short to scroll, or contain no compatible collections.
watch([options, getNextPageCursor], ([items, cursor]) => {
  if (cursor && (items.length < 10 || items.length <= lastVisible)) return getNextPage()
})

watch(chosen, (id) => {
  emit(
    'change-collection',
    collections.value.find((collection) => collection.id === id),
  )
})

watch(
  () => props.requiredKinds,
  () => {
    if (chosen.value && !accepting.value.some((item) => item.id === chosen.value)) {
      setCollection(null, false)
    }
  },
)

watch(
  () => props.orbitId,
  async (orbitId) => {
    lastVisible = 0
    setCollection(null, false)
    if (!orbitId || !props.organizationId) {
      reset()
      return
    }
    setParams({ ...getParams(), organization_id: props.organizationId, orbit_id: orbitId })
    try {
      await getInitialPage()
    } catch (error) {
      toast.add(errorToast(error))
    }
  },
)
</script>
