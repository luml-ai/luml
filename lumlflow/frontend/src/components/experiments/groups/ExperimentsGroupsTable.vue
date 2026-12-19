<template>
  <ExperimentList
    :rows="groupsStore.data"
    :selected="groupsStore.selectedGroups"
    columns="180px 180px 180px 1fr 280px"
    min-width="1100px"
    :loading="loading || groupsStore.isLoading"
    empty="No experiment groups found."
    @select="groupsStore.setSelectedGroups"
    @open="onRowClick"
    @lazy-load="groupsStore.onLazyLoad"
  >
    <template #header>
      <div
        v-for="column in sortableColumns"
        :key="column.key"
        role="columnheader"
        :aria-sort="sortOrder(column.key)"
        class="sortable"
      >
        <button
          type="button"
          class="flex gap-2 items-center cursor-pointer w-full h-full"
          @click="onSort(column.key)"
        >
          {{ column.label }}
          <component
            :is="sortIcon[sortOrder(column.key)]"
            size="var(--p-datatable-sort-icon-size)"
            color="var(--p-datatable-sort-icon-color)"
          />
        </button>
      </div>
      <div role="columnheader">Tags</div>
    </template>
    <template #row="{ row }">
      <div role="cell" v-tooltip.top="row.name.length > 14 ? row.name : null">
        {{ cutStringOnMiddle(row.name, 14) }}
      </div>
      <div role="cell">{{ dateToText(row.created_at) }}</div>
      <div role="cell">{{ dateToText(row.last_modified) }}</div>
      <div role="cell"><ColumnDescription :description="row.description" /></div>
      <div role="cell"><ColumnTags :tags="row.tags || []" :width="220" /></div>
    </template>
  </ExperimentList>
</template>

<script setup lang="ts">
import { ArrowDown, ArrowUp, ArrowUpDown } from '@lucide/vue'
import { useToast } from '@luml/lui'
import type { GetGroupsParams } from '@/api/api.interface'
import type { Group } from '@/store/groups/groups.interface'
import ExperimentList from '@/components/table/ExperimentList.vue'
import { useGroupsStore } from '@/store/groups'
import { ROUTE_NAMES } from '@/router/router.const'
import { useRouter } from 'vue-router'
import { onBeforeMount, onBeforeUnmount, ref } from 'vue'
import { dateToText } from '@/helpers/date'
import { errorToast } from '@/toasts'
import { cutStringOnMiddle } from '@/helpers/string'
import ColumnTags from '@/components/table/ColumnTags.vue'
import ColumnDescription from '@/components/table/ColumnDescription.vue'

const toast = useToast()

const router = useRouter()

const groupsStore = useGroupsStore()

const loading = ref(true)

const sortableColumns = [
  { key: 'name', label: 'Group name' },
  { key: 'created_at', label: 'Creation time' },
  { key: 'last_modified', label: 'Last modified' },
  { key: 'description', label: 'Description' },
] as const
const sortIcon = { ascending: ArrowUp, descending: ArrowDown, none: ArrowUpDown }

function sortOrder(key: GetGroupsParams['sort_by']): keyof typeof sortIcon {
  const { sort_by, order } = groupsStore.queryParams
  if (key !== sort_by) return 'none'
  return order === 'asc' ? 'ascending' : 'descending'
}

function onRowClick({ id }: Group): void {
  if (id) router.push({ name: ROUTE_NAMES.EXPERIMENT, params: { groupId: id } })
}

function onSort(key: GetGroupsParams['sort_by']): void {
  groupsStore.setQueryParams({
    ...groupsStore.queryParams,
    sort_by: key,
    order: sortOrder(key) === 'ascending' ? 'desc' : 'asc',
  })
}

onBeforeMount(async () => {
  try {
    await groupsStore.getInitialPage()
  } catch (error) {
    toast.add(errorToast(error))
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(() => {
  groupsStore.reset()
})
</script>

<style scoped>
.sortable {
  height: 100%;
}
.sortable button:focus-visible {
  outline: var(--p-focus-ring-width) solid var(--p-focus-ring-color);
  outline-offset: calc(-1 * var(--p-focus-ring-width));
}
.sortable:hover {
  background: var(--p-datatable-header-cell-hover-background);
}
.sortable:not([aria-sort='none']) {
  color: var(--p-datatable-header-cell-selected-color);
  background: var(--p-datatable-header-cell-selected-background);
}
</style>
