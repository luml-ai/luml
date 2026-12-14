<template>
  <div>
    <div class="content">
      <TableToolbar
        :selected-metrics="visibleMetrics"
        :selected-artifacts="selectedArtifacts"
        :loading-selection="pickAll && isLoading"
        :metrics="allMetricsKeys"
        @update:selected-metrics="(val) => updateSelectedMetrics(val)"
        @clear-selected-artifacts="resetSelectedArtifacts"
        @update-selected-artifacts="setSelectedArtifacts"
      ></TableToolbar>
      <div class="scroll">
        <div role="table" aria-label="Artifacts" :aria-busy="isLoading" class="artifacts">
          <div class="row heading" role="row">
            <div role="columnheader">
              <LuiCheckbox
                aria-label="Select all artifacts"
                :model-value="pickAll"
                @update:model-value="onSelectAllChange($event === true)"
              />
            </div>
            <div
              v-for="column in columns"
              :key="column.key"
              role="columnheader"
              :aria-sort="
                sort?.key === column.key
                  ? sort.direction === 'asc'
                    ? 'ascending'
                    : 'descending'
                  : undefined
              "
            >
              <button v-if="column.sortable" type="button" class="sort" @click="onSort(column.key)">
                <span>{{ column.label }}</span>
                <ArrowUpDown v-if="sort?.key !== column.key" :size="14" />
                <ArrowUp v-else-if="sort.direction === 'asc'" :size="14" />
                <ArrowDown v-else :size="14" />
              </button>
              <template v-else>{{ column.label }}</template>
              <LuiPopover
                v-if="column.key === 'type' && showTypeFilter"
                aria-label="Filter by type"
              >
                <template #trigger>
                  <LuiButton
                    variant="text"
                    size="small"
                    aria-label="Filter by type"
                    :severity="types.length ? 'primary' : 'secondary'"
                  >
                    <template #icon><ListFilter :size="14" /></template>
                  </LuiButton>
                </template>
                <TypeColumnFilter v-model="types" />
              </LuiPopover>
            </div>
          </div>
          <LuiVirtualList
            :items="list"
            :item-size="62"
            :item-key="(item) => item.id"
            lazy
            @lazy-load="onLazyLoad"
            class="rows"
          >
            <template #empty>
              <LuiProgressSpinner v-if="showLoader" />
              <div v-else class="placeholder">No artifacts to show. Add artifact to the table.</div>
            </template>
            <template #item="{ item }">
              <div
                class="row"
                role="row"
                :class="{ clickable: item.status === ArtifactStatusEnum.uploaded }"
                @click="openArtifact(item, $event)"
              >
                <div role="cell" @click.stop>
                  <LuiCheckbox
                    :aria-label="'Select ' + item.name"
                    :model-value="selectedIds.has(item.id)"
                    @update:model-value="toggleArtifact(item)"
                  />
                </div>
                <div role="cell">
                  <NameColumnBody
                    :name="item.name"
                    :id="item.id"
                    :column-body-style="columnBodyStyle"
                  />
                </div>
                <div role="cell"><TypeColumnBody :data="item" /></div>
                <div role="cell">{{ new Date(item.created_at).toLocaleString() }}</div>
                <div role="cell">
                  <div class="description" v-tooltip="item.description">
                    {{ item.description || '-' }}
                  </div>
                </div>
                <div role="cell"><StatusColumnBody :status="item.status" /></div>
                <div role="cell"><TagsList v-if="item.tags" :tags="item.tags" /></div>
                <div role="cell">{{ getSizeText(item.size) }}</div>
                <div
                  v-for="key in visibleMetrics"
                  :key="key"
                  role="cell"
                  v-tooltip="String(item.extra_values?.[key] ?? '')"
                >
                  {{ item.extra_values?.[key] ?? '-' }}
                </div>
              </div>
            </template>
          </LuiVirtualList>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import {
  LuiButton,
  LuiCheckbox,
  LuiPopover,
  LuiProgressSpinner,
  LuiVirtualList,
  useToast,
  type TableSort,
} from '@luml/lui'
import { ArrowDown, ArrowUp, ArrowUpDown, ListFilter } from '@lucide/vue'
import {
  ArtifactStatusEnum,
  type GetArtifactsListParams,
  type ArtifactListed,
  type ArtifactTypeEnum,
} from '@/lib/api/artifacts/interfaces'
import { computed, onBeforeMount, onUnmounted, ref, watch } from 'vue'
import { useArtifactsStore } from '@/stores/artifacts'
import { simpleErrorToast } from '@/constants/toasts'
import { useRouter, useRoute } from 'vue-router'
import { useCollectionsStore } from '@/stores/collections'
import { columnBodyStyle } from './models-table.data'
import { useArtifactsList } from '@/hooks/useArtifactsList'
import { getErrorMessage, getSizeText } from '@/helpers/helpers'
import { until, useDebounceFn } from '@vueuse/core'
import axios from 'axios'
import { OrbitCollectionTypeEnum } from '@/lib/api/orbit-collections/interfaces'
import TableToolbar from './TableToolbar.vue'
import TagsList from './TagsList.vue'
import NameColumnBody from './NameColumnBody.vue'
import StatusColumnBody from './StatusColumnBody.vue'
import TypeColumnBody from './TypeColumnBody.vue'
import TypeColumnFilter from './TypeColumnFilter.vue'

const INITIAL_VISIBLE_METRICS_COUNT = 20

const artifactsStore = useArtifactsStore()
const toast = useToast()
const router = useRouter()
const route = useRoute()
const collectionsStore = useCollectionsStore()
const {
  setRequestInfo,
  getInitialPage,
  getNextPage,
  hasNextPage,
  list,
  reset,
  onLazyLoad,
  setSortData,
  isLoading,
  setLoading,
  setTypesQuery,
} = useArtifactsList()

const selectedArtifacts = ref<ArtifactListed[]>([])
const pickAll = ref(false)
let selectionVersion = 0
const allMetricsKeys = ref<string[]>([])
const visibleMetrics = ref<string[]>([])
const types = ref<ArtifactTypeEnum[]>([])
const sort = ref<TableSort>()
const selectedIds = computed(() => new Set(selectedArtifacts.value.map((item) => item.id)))
const columns = computed(() => [
  { key: 'name', label: 'Name', sortable: true },
  { key: 'type', label: 'Type', sortable: false },
  { key: 'created_at', label: 'Creation time', sortable: true },
  { key: 'description', label: 'Description', sortable: true },
  { key: 'status', label: 'Status', sortable: true },
  { key: 'tags', label: 'Tags', sortable: false },
  { key: 'size', label: 'Size', sortable: true },
  ...visibleMetrics.value.map((key) => ({ key, label: key, sortable: true })),
])

const showLoader = computed(() => {
  return isLoading.value && list.value.length === 0
})
const showTypeFilter = computed(() => {
  return collectionsStore.currentCollection?.type === OrbitCollectionTypeEnum.mixed
})

function toggleArtifact(item: ArtifactListed): void {
  setSelectedArtifacts(
    selectedIds.value.has(item.id)
      ? selectedArtifacts.value.filter((artifact) => artifact.id !== item.id)
      : [...selectedArtifacts.value, item],
  )
}

function openArtifact(item: ArtifactListed, event: MouseEvent): void {
  if (event.target instanceof Element && event.target.closest('button, a')) return
  if (item.id && item.status === ArtifactStatusEnum.uploaded) {
    router.push({ name: 'artifact', params: { artifactId: item.id } })
  }
}

function resetSelectedArtifacts() {
  pickAll.value = false
  selectionVersion += 1
  selectedArtifacts.value = []
}

function setSelectedArtifacts(artifacts: ArtifactListed[]): void {
  pickAll.value = false
  selectionVersion += 1
  selectedArtifacts.value = artifacts
}

async function onSelectAllChange(checked: boolean): Promise<void> {
  resetSelectedArtifacts()
  if (!checked) return
  pickAll.value = true
  selectedArtifacts.value = [...list.value]
  const version = selectionVersion
  try {
    while (pickAll.value && version === selectionVersion) {
      await until(isLoading).toBe(false)
      if (!pickAll.value || version !== selectionVersion || !hasNextPage.value) break
      try {
        await getNextPage()
      } catch (e) {
        if (!axios.isCancel(e)) throw e
      }
    }
  } catch (e) {
    if (version !== selectionVersion) return
    pickAll.value = false
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to select all artifacts')))
  }
}

async function getMetricsKeys() {
  try {
    const metrics = await artifactsStore.getArtifactsExtraValues()
    allMetricsKeys.value = metrics
    visibleMetrics.value = allMetricsKeys.value.slice(0, INITIAL_VISIBLE_METRICS_COUNT)
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load metrics')))
  }
}

async function initList() {
  try {
    setLoading(true)
    reset()
    resetSelectedArtifacts()
    await getMetricsKeys()
    setRequestInfo({
      organizationId: String(route.params.organizationId),
      orbitId: String(route.params.id),
      collectionIds: [String(collectionsStore.currentCollection?.id)],
    })
    await getInitialPage()
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load artifacts')))
  } finally {
    setLoading(false)
  }
}

const updateSelectedMetrics = useDebounceFn((metrics: string[] | undefined | null) => {
  if (!metrics) {
    visibleMetrics.value = []
    return
  }
  visibleMetrics.value = metrics
}, 500)

function onSort(key: string): void {
  const direction = sort.value?.key === key && sort.value.direction === 'asc' ? 'desc' : 'asc'
  sort.value = { key, direction }
  setSortData({ sort_by: key as GetArtifactsListParams['sort_by'], order: direction })
}

watch(list, (data) => {
  if (!selectedArtifacts.value.length && !pickAll.value) return
  const artifactsById = new Map(data.map((artifact) => [artifact.id, artifact]))
  selectedArtifacts.value = selectedArtifacts.value.map(
    (artifact) => artifactsById.get(artifact.id) || artifact,
  )
  if (pickAll.value) {
    selectedArtifacts.value = [
      ...selectedArtifacts.value,
      ...data.filter((artifact) => !selectedIds.value.has(artifact.id)),
    ]
  }
})

watch(types, (value) => {
  resetSelectedArtifacts()
  setTypesQuery(value)
})

onBeforeMount(initList)
onUnmounted(resetSelectedArtifacts)
</script>

<style scoped>
.content {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
  overflow: hidden;
}

.description {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.scroll {
  overflow-x: auto;
}
.artifacts {
  width: max-content;
  min-width: 100%;
  font-size: 14px;
}
.rows {
  height: calc(100vh - 340px);
}
.row {
  display: grid;
  grid-template-columns: 52px 212px 132px 212px 235px 182px 235px 132px;
  grid-auto-columns: 132px;
  grid-auto-flow: column;
  align-items: center;
  height: 62px;
  border-bottom: 1px solid var(--p-content-border-color);
}
.row > div {
  padding: 0 16px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.heading {
  font-weight: 600;
  height: 48px;
}
.heading > div,
.sort {
  display: flex;
  align-items: center;
  gap: 8px;
}
.sort {
  font: inherit;
  color: inherit;
  max-width: 100%;
  cursor: pointer;
}
.sort span {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.sort svg {
  flex: none;
}
.clickable {
  cursor: pointer;
}
.clickable:hover {
  background: var(--p-content-hover-background);
}
.placeholder {
  padding: 25px 16px;
}

@media (min-width: 768px) {
  .content {
    margin: 0 -88px;
  }
}
</style>
