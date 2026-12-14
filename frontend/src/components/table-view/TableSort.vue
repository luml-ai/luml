<template>
  <LuiPopover v-model:open="isPopoverOpen" aria-label="Sort" @hide="onPopoverHide">
    <template #trigger>
      <LuiButton class="trigger" severity="secondary" variant="outlined" aria-label="Sort">
        <span class="button-label">Sort</span>
        <ArrowDownUp :size="14" />
        <LuiBadge v-if="multiSortMeta.length" :value="multiSortMeta.length" class="count" />
      </LuiButton>
    </template>
    <div class="popover-wrapper">
      <div class="sort-list">
        <div v-for="sortItem in sortData" :key="sortItem.id" class="sort-item">
          <LuiSelect
            :options="
              columnsForSelect.map((value) => ({
                value,
                label: value,
                disabled: isOptionDisabled(value, sortItem.id),
              }))
            "
            aria-label="Sort column"
            v-model="sortItem.selectedColumn"
          />
          <LuiRadioGroup v-model="sortItem.sortOrder" :options="sortOrders" />
          <LuiButton
            v-if="sortData.length > 1"
            severity="secondary"
            variant="outlined"
            @click="deleteSort(sortItem.id)"
          >
            <template #icon>
              <Trash2 width="14" height="14" />
            </template>
          </LuiButton>
        </div>
      </div>
      <div class="divider" />
      <div class="popover-footer">
        <LuiButton
          :style="{ visibility: canAddSort ? 'visible' : 'hidden' }"
          label="Add sort"
          variant="text"
          @click="addSort"
        >
          <template #icon>
            <Plus width="14" height="14" />
          </template>
        </LuiButton>
        <div class="popover-footer-buttons">
          <LuiButton label="Clear" severity="secondary" variant="outlined" @click="clear" />
          <LuiButton
            label="Apply"
            severity="secondary"
            :disabled="!isSortAvailable"
            @click="apply"
          />
        </div>
      </div>
    </div>
  </LuiPopover>
</template>

<script setup lang="ts">
import { LuiBadge, LuiButton, LuiPopover, LuiRadioGroup, LuiSelect } from '@luml/lui'
import { computed, ref, watch } from 'vue'
import { ArrowDownUp, Trash2, Plus } from '@lucide/vue'

type Props = {
  columns: string[]
  multiSortMeta: { field: string; order: 1 | -1 }[]
}
type Emits = {
  (event: 'update:multiSortMeta', sortMeta: Props['multiSortMeta']): void
}
type SortItem = {
  id: number
  selectedColumn: string
  sortOrder: '1' | '-1' | null
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()
const isPopoverOpen = ref(false)

const sortOrders = [
  { label: 'A -> Z', value: '1' },
  { label: 'Z -> A', value: '-1' },
]
function getInitialSortData(): SortItem[] {
  if (props.multiSortMeta.length) {
    return props.multiSortMeta.map((meta, i) => ({
      id: i + 1,
      selectedColumn: meta.field,
      sortOrder: String(meta.order) as '1' | '-1',
    }))
  }
  if (!props.columns.length) return []
  return [{ id: 1, selectedColumn: props.columns[0] ?? '', sortOrder: null }]
}

const sortData = ref<SortItem[]>(getInitialSortData())

const canAddSort = computed(() => {
  const usedColumns = new Set(sortData.value.map((item) => item.selectedColumn))
  return props.columns.some((col) => !usedColumns.has(col))
})

const isSortAvailable = computed(() => {
  return sortData.value.reduce((acc, item) => {
    if (!item.selectedColumn || !item.sortOrder) acc = false
    return acc
  }, true)
})
const columnsForSelect = computed(() => {
  const columnsForSelect = [...props.columns]

  const selected = sortData.value
    .filter((item) => !columnsForSelect.includes(item.selectedColumn))
    .map((item) => item.selectedColumn)

  columnsForSelect.push(...selected)

  return columnsForSelect
})

function deleteSort(id: number) {
  sortData.value = sortData.value.filter((item) => item.id !== id)
}
function addSort() {
  const selectedColumnsNames = sortData.value.map((item) => item.selectedColumn)
  const currentColumn = props.columns.find((column) => !selectedColumnsNames.includes(column))
  sortData.value.push({
    id: (sortData.value.at(-1)?.id ?? 0) + 1,
    selectedColumn: currentColumn || '',
    sortOrder: null,
  })
}
function clear() {
  sortData.value = [
    {
      id: 1,
      selectedColumn: props.columns[0] ?? '',
      sortOrder: null,
    },
  ]
  emit('update:multiSortMeta', [])
  isPopoverOpen.value = false
}
function apply() {
  if (!isSortAvailable.value) return
  const newMultiSortMeta = sortData.value.map((item) => ({
    field: item.selectedColumn,
    order: Number(item.sortOrder) as 1 | -1,
  }))
  emit('update:multiSortMeta', newMultiSortMeta)
  isPopoverOpen.value = false
}
function isOptionDisabled(option: string, id: number) {
  return !!sortData.value.find((item) => item.selectedColumn === option && item.id !== id)
}
function onPopoverHide() {
  sortData.value = getInitialSortData()
  isPopoverOpen.value = false
}
watch(
  [() => props.multiSortMeta, () => props.columns],
  () => {
    if (!isPopoverOpen.value) {
      sortData.value = getInitialSortData()
    }
  },
  { deep: true },
)
</script>

<style scoped>
.trigger {
  position: relative;
}
.trigger .count {
  position: absolute;
  top: 0;
  right: 0;
  transform: translate(50%, -50%);
}
.divider {
  margin: 1rem 0;
}
.popover-wrapper {
  padding: 1.5rem;
  width: 639px;
  max-width: calc(100vw - 24px);
}

.popover-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.popover-footer-buttons {
  display: flex;
  gap: 12px;
}

.sort-list {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}

.sort-item {
  display: grid;
  gap: 1.5rem;
  grid-template-columns: 1fr auto 35px;
  align-items: center;
}

@media (max-width: 768px) {
  .button-label {
    display: none;
  }
  .popover-wrapper {
    padding: 0;
    padding-top: 8px;
  }
}
</style>
