<template>
  <div class="toolbar">
    <div class="rich-control search-control">
      <LuiInput
        :model-value="search"
        size="small"
        placeholder="Search"
        class="rich-control-item"
        @update:model-value="updateSearch"
      >
        <template #suffix
          ><Search class="search-icon" :size="12" color="var(--p-form-field-icon-color)"
        /></template>
      </LuiInput>
      <LuiButton
        severity="secondary"
        variant="outlined"
        size="small"
        class="rich-control-button"
        aria-label="Clear search"
        @click="clearSearch"
      >
        <template #icon>
          <X :size="12" />
        </template>
      </LuiButton>
    </div>
    <div class="rich-control type-control">
      <LuiSelect
        v-model="types"
        :options="COLLECTION_TYPE_OPTIONS"
        multiple
        compact
        size="small"
        placeholder="Type"
        aria-label="Type"
        class="rich-control-item"
      >
        <template #trigger-icon><UiSelectChevron class="chevron" /></template>
      </LuiSelect>
      <LuiButton
        severity="secondary"
        variant="outlined"
        size="small"
        class="rich-control-button"
        aria-label="Clear types"
        @click="clearTypes"
      >
        <template #icon>
          <X :size="12" />
        </template>
      </LuiButton>
    </div>
    <div class="rich-control tag-control">
      <UiRichTagsSelect v-model="tags" :options="collectionsStore.collectionsTags" />
      <LuiButton
        severity="secondary"
        variant="outlined"
        size="small"
        class="rich-control-button"
        aria-label="Clear tags"
        @click="clearTags"
      >
        <template #icon>
          <X :size="12" />
        </template>
      </LuiButton>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { OrbitCollectionTypeEnum } from '@/lib/api/orbit-collections/interfaces'
import { LuiInput, LuiSelect, LuiButton } from '@luml/lui'
import { Search, X } from '@lucide/vue'
import { COLLECTION_TYPE_OPTIONS } from './collection.const'
import { useCollectionsStore } from '@/stores/collections'
import UiSelectChevron from '@/components/ui/UiSelectChevron.vue'
import UiRichTagsSelect from '@/components/ui/UiRichTagsSelect.vue'

const collectionsStore = useCollectionsStore()

const search = defineModel<string>('search')
const types = defineModel<OrbitCollectionTypeEnum[]>('types', { default: () => [] })
const tags = defineModel<string[]>('tags', { default: () => [] })

function updateSearch(val: string | null | undefined) {
  search.value = val ?? undefined
}

function clearSearch() {
  if (!search.value) return
  search.value = undefined
}

function clearTypes() {
  if (types.value.length === 0) return
  types.value = []
}

function clearTags() {
  if (tags.value.length === 0) return
  tags.value = []
}
</script>

<style scoped>
.toolbar {
  margin-bottom: 16px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 20px;
}

.search-icon {
  margin-right: -1px;
}
.chevron {
  margin-right: calc(
    (var(--p-multiselect-dropdown-width) - 1em) / 2 - var(--p-inputtext-sm-padding-x)
  );
}
.search-control {
  width: 240px;
}

.type-control {
  width: 183px;
}

.rich-control {
  --p-inputtext-border-radius: 8px 0 0 8px;
  display: flex;
}

.rich-control-item {
  width: 100%;
  height: 100%;
}

.rich-control-button {
  border-radius: 0 8px 8px 0;
  border-left: none !important;
  background-color: var(--p-inputtext-background);
  border-color: var(--p-inputtext-border-color) !important;
  width: 23px !important;
  aspect-ratio: auto;
  padding: 0;
  flex-shrink: 0;
}
</style>
