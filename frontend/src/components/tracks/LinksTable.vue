<template>
  <div class="links-table" role="table" aria-label="Linked artifacts" :aria-busy="isLoading">
    <div class="row heading" role="row">
      <div role="columnheader">
        <LuiCheckbox
          aria-label="Select all loaded links"
          :disabled="!entriesList.length"
          :model-value="allSelected"
          @update:model-value="toggleAll"
        />
      </div>
      <div role="columnheader">Artifact ID</div>
      <div
        v-for="column in columns"
        :key="column.key"
        role="columnheader"
        :aria-sort="sortDirection(column.key)"
      >
        <button class="sort" type="button" @click="onSort(column.key)">
          {{ column.label }}
          <component :is="sortIcon(column.key)" :size="14" />
        </button>
      </div>
    </div>
    <LuiVirtualList
      :items="entriesList"
      class="entries"
      :item-size="62"
      :item-key="(entry) => entry.id"
      lazy
      @lazy-load="onLazyLoad"
    >
      <template #empty>
        <div class="placeholder">
          <LuiProgressSpinner v-if="isLoading" style="width: 40px; height: 40px" />
          <template v-else>No links to show. Add link to the table.</template>
        </div>
      </template>
      <template #item="{ item: data }">
        <div
          role="row"
          class="row entry"
          :aria-selected="selected.has(data.id)"
          @click="toggleEntry(data)"
        >
          <div role="cell" @click.stop>
            <LuiCheckbox
              :aria-label="'Select ' + (data.artifact_name ?? data.id)"
              :model-value="selected.has(data.id)"
              @update:model-value="toggleEntry(data)"
            />
          </div>
          <div role="cell">
            <router-link
              @click.stop
              :to="{
                name: 'artifact',
                params: {
                  organizationId: route.params.organizationId,
                  id: route.params.id,
                  collectionId: data.artifact_collection_id,
                  artifactId: data.artifact_id,
                },
              }"
              class="id"
            >
              {{ data.id }}
            </router-link>
          </div>

          <div role="cell" class="name">{{ data.artifact_name }}</div>

          <div role="cell" class="description-wrapper">
            <div v-tooltip.top="data.artifact_description" class="description">
              {{ data.artifact_description }}
            </div>
          </div>

          <div role="cell" class="stage">
            <LuiTag
              v-if="data.stage_name"
              :severity="getStageTagSeverity(data.stage_name)"
              class="stage-tag"
            >
              {{ data.stage_name }}
            </LuiTag>
          </div>

          <div role="cell" class="version">v{{ data.version }}</div>

          <div role="cell" class="creation-time">
            {{ new Date(data.created_at).toLocaleString() }}
          </div>
        </div>
      </template>
    </LuiVirtualList>
  </div>
</template>
<script setup lang="ts">
import { computed, onBeforeMount } from 'vue'
import { useTrackEntriesList } from '@/hooks/useTrackEntriesList'
import { LuiVirtualList, LuiCheckbox, LuiTag, LuiProgressSpinner, useToast } from '@luml/lui'
import { ArrowDown, ArrowUp, ArrowUpDown } from '@lucide/vue'
import { useArtifactLinksStore } from '@/stores/artifact-links/artifact-links'
import { getStageTagSeverity } from './tracks.const'
import { useRoute } from 'vue-router'
import { simpleErrorToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import type { GetTrackEntriesListParams, TrackEntry } from '@/lib/api/orbit-tracks/interfaces'

const artifactLinksStore = useArtifactLinksStore()
const route = useRoute()
const toast = useToast()
const {
  entriesList,
  isLoading,
  onLazyLoad,
  reset,
  setRequestInfo,
  getInitialPage,
  sortData,
  setSortData,
} = useTrackEntriesList(20, true)

type SortKey = NonNullable<GetTrackEntriesListParams['sort_by']>
const columns = [
  { key: 'artifact_name', label: 'Artifact name' },
  { key: 'description', label: 'Description' },
  { key: 'stage', label: 'Stage' },
  { key: 'version', label: 'Version' },
  { key: 'created_at', label: 'Creation time' },
] satisfies { key: SortKey; label: string }[]
const selected = computed(
  () => new Set(artifactLinksStore.selectedEntries.map((entry) => entry.id)),
)
const allSelected = computed(
  () =>
    entriesList.value.length > 0 &&
    entriesList.value.every((entry) => selected.value.has(entry.id)),
)

function toggleAll(): void {
  artifactLinksStore.selectedEntries = allSelected.value ? [] : [...entriesList.value]
}

function toggleEntry(entry: TrackEntry): void {
  if (selected.value.has(entry.id)) artifactLinksStore.removeSelectedEntry(entry)
  else artifactLinksStore.addSelectedEntry(entry)
}

const requestInfo = computed(() => {
  return {
    organizationId: String(route.params.organizationId),
    orbitId: String(route.params.id),
    trackId: String(route.params.trackId),
  }
})

function sortDirection(key: SortKey): 'ascending' | 'descending' | undefined {
  if (sortData.value.sort_by !== key) return
  return sortData.value.order === 'asc' ? 'ascending' : 'descending'
}

function sortIcon(key: SortKey): typeof ArrowUp {
  const direction = sortDirection(key)
  if (!direction) return ArrowUpDown
  return direction === 'ascending' ? ArrowUp : ArrowDown
}

function onSort(key: SortKey): void {
  const descending = sortData.value.sort_by === key && sortData.value.order === 'asc'
  setSortData({ sort_by: key, order: descending ? 'desc' : 'asc' })
  initList()
}

async function initList(): Promise<void> {
  try {
    reset()
    artifactLinksStore.clearSelectedEntries()
    setRequestInfo(requestInfo.value)
    await getInitialPage()
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load artifacts')))
  }
}

onBeforeMount(initList)
</script>

<style scoped>
.links-table {
  overflow-x: auto;
  font-size: 14px;
}
.links-table .entries {
  max-height: calc(100vh - 340px);
  height: auto;
  min-width: 1060px;
}
.row {
  display: grid;
  min-width: 1060px;
  grid-template-columns: 60px 1.8fr 2fr 2fr 1.4fr 1fr 1.8fr;
  align-items: center;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
  background: var(--p-card-background);
}
.row > div {
  padding: 0 16px;
  overflow: hidden;
}
.heading {
  height: 44px;
  color: var(--p-datatable-header-cell-color);
  font-weight: 500;
  background: var(--p-datatable-header-cell-background);
}
.sort {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0;
  background: transparent;
  font: inherit;
  color: inherit;
  cursor: pointer;
  border: none;
}
.entry {
  height: 62px;
  cursor: pointer;
}
.entry:hover {
  background: var(--p-datatable-row-hover-background);
}
.entry[aria-selected='true'] {
  background: var(--p-datatable-row-selected-background);
}
.placeholder {
  padding: 25px 16px;
  color: var(--p-text-muted-color);
}

.id {
  width: 148px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--p-text-link-color);
  text-decoration: underline;
  display: inline-block;
  transition: color 0.3s;
}

.id:hover {
  color: var(--p-text-link-hover-color);
}

.name {
  max-width: 100%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.description-wrapper {
  height: 34px;
  display: flex;
  align-items: center;
}

.description {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  line-clamp: 2;
}

.stage-tag {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.version {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.creation-time {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
</style>
