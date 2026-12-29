<template>
  <div class="field">
    <label :for="controlId" class="label" :class="{ required: required }">Track</label>
    <LuiSelect
      v-model="modelValue"
      :id="controlId"
      :name="name"
      placeholder="Select track"
      fluid
      :options="options"
      :disabled="disabled"
      :item-size="options.length >= 10 ? 107 : undefined"
      :loading="isLoading"
      @load-more="getNextPage"
    >
      <template #header>
        <div class="search-wrapper">
          <LuiInput v-model="search" placeholder="Search tracks" size="small" fluid @keydown.stop>
            <template #suffix><Search :size="12" /></template>
          </LuiInput>
        </div>
      </template>
      <template #option="{ option }">
        <TrackCardSmall
          v-if="optionsById.has(String(option.value))"
          :data="optionsById.get(String(option.value))!"
        />
      </template>
    </LuiSelect>
  </div>
</template>

<script setup lang="ts">
import { LuiInput, LuiSelect, useToast } from '@luml/lui'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'
import { computed, ref, watch } from 'vue'
import { useTracksList } from '@/hooks/useTracksList'
import { Search } from '@lucide/vue'
import { useDebounceFn } from '@vueuse/core'
import TrackCardSmall from './TrackCardSmall.vue'
import type { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'

type Props = {
  controlId?: string
  required?: boolean
  name?: string
  disabled: boolean
  organizationId: string
  orbitId: string
  types?: ArtifactTypeEnum[]
  hiddenTracks?: string[]
}

const props = withDefaults(defineProps<Props>(), {
  controlId: 'track',
  required: false,
  name: 'track',
  hiddenTracks: () => [],
})

const toast = useToast()
const {
  tracksList,
  setRequestInfo,
  getInitialPage,
  reset,
  getNextPage,
  isLoading,
  setSearchQuery,
  searchQuery,
  setTypesQuery,
} = useTracksList()

const search = ref(searchQuery.value)

const optionsById = computed(
  () =>
    new Map(
      tracksList.value
        .filter((track) => !props.hiddenTracks.includes(track.id))
        .map((track) => [track.id, track]),
    ),
)
const options = computed(() =>
  Array.from(optionsById.value, ([value, track]) => ({ label: track.name, value })),
)

const modelValue = defineModel<string | null>()

async function refreshList() {
  try {
    reset()
    setRequestInfo({
      organizationId: props.organizationId,
      orbitId: props.orbitId,
    })
    await getInitialPage()
  } catch (e) {
    const message = getErrorMessage(e, 'Failed to load tracks')
    toast.add(simpleErrorToast(message))
  }
}

async function onRequestInfoChange() {
  if (props.types) {
    setTypesQuery(props.types)
  }
  refreshList()
}

const debouncedSetSearchQuery = useDebounceFn((query: string) => {
  setSearchQuery(query)
  refreshList()
}, 500)

watch(search, (value) => {
  debouncedSetSearchQuery(value)
})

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

.search-wrapper {
  padding: 4px 4px 8px;
}
</style>
