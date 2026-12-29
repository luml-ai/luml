<template>
  <LuiPopover
    v-model:open="isPopoverOpen"
    aria-label="Output fields"
    @hide="onPopoverHide"
    style="width: min(398px, calc(100vw - 24px))"
  >
    <template #trigger>
      <LuiButton class="trigger" severity="secondary" variant="outlined" aria-label="Output fields">
        <span class="button-label">Output fields</span>
        <Bolt :size="14" />
      </LuiButton>
    </template>
    <div class="popover-wrapper">
      <div class="main">
        <h4 class="title">Set type for each column</h4>
        <LuiInput placeholder="Find column" v-model="searchValue" fluid class="input" />
        <div class="list">
          <div v-for="column in searchedColumns" :key="column.name" class="column">
            <div class="item-title">
              <span class="label">{{ cutStringOnMiddle(column.name, 24) }}</span>
              <component
                :is="typesIcons[column.type]"
                width="16"
                height="16"
                color="var(--p-icon-muted-color)"
                class="variant-icon"
              ></component>
            </div>
            <ui-custom-radio v-model="column.variant" :options="['input', 'output']" />
          </div>
        </div>
      </div>
      <div class="divider" />
      <div class="popover-footer">
        <LuiButton label="Apply" severity="secondary" @click="apply" />
      </div>
    </div>
  </LuiPopover>
</template>

<script setup lang="ts">
import { LuiButton, LuiInput, LuiPopover } from '@luml/lui'
import type { ColumnType, PromptFusionColumn } from '@/hooks/useDataTable'
import { computed, ref, watch, type FunctionalComponent } from 'vue'
import { Bolt, CalendarFold, Hash, CaseUpper } from '@lucide/vue'
import { cutStringOnMiddle } from '@/helpers/helpers'
import UiCustomRadio from '@/components/ui/UiCustomRadio.vue'

const typesIcons: Record<ColumnType, FunctionalComponent> = {
  number: Hash,
  date: CalendarFold,
  string: CaseUpper,
}

type Props = {
  columns: PromptFusionColumn[]
  columnTypes: Record<string, ColumnType>
  selectedColumns: string[]
}

const props = defineProps<Props>()

const isPopoverOpen = ref(false)
const searchValue = ref('')
const columnsState = ref(fillColumnsState())

const searchedColumns = computed(() =>
  columnsState.value.filter((column) =>
    column.name.toLowerCase().includes(searchValue.value.toLowerCase()),
  ),
)

function apply() {
  columnsState.value.map((column) => {
    const currentColumn = props.columns.find((c) => c.name === column.name)
    if (currentColumn) currentColumn.variant = column.variant
  })
  isPopoverOpen.value = false
}
function fillColumnsState() {
  const availableColumns = props.selectedColumns.length
    ? props.columns.filter((column) => props.selectedColumns.includes(column.name))
    : props.columns
  return availableColumns.map((column) => ({
    name: column.name,
    type: props.columnTypes[column.name],
    variant: column.variant,
  }))
}
function onPopoverHide() {
  searchValue.value = ''
  columnsState.value = fillColumnsState()
}

watch(
  () => props.selectedColumns,
  () => {
    columnsState.value = fillColumnsState()
  },
  { deep: true },
)
</script>

<style scoped>
.variant-icon {
  margin-left: 4px;
}
.popover-wrapper {
  padding: 14px;
}
.title {
  font-size: 16px;
  font-weight: 500;
  margin-bottom: 20px;
}
.input {
  margin-bottom: 20px;
}
.list {
  padding: 16px 8px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-height: 205px;
  overflow-y: auto;
}
.column {
  display: flex;
  align-items: center;
  gap: 4px;
}
.item-title {
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.label {
  font-size: 14px;
  color: var(--p-datatable-header-cell-color);
  font-weight: var(--p-datatable-column-title-font-weight);
}
.variant-icon {
  flex: 0 0 auto;
}
.divider {
  margin-top: 0;
}
.popover-footer {
  display: flex;
  justify-content: flex-end;
}
</style>
