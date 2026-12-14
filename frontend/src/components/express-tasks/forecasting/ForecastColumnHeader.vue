<template>
  <div class="column-header" :data-testid="`forecast-header-${column}`">
    <div class="column-header-title">
      <span
        v-tooltip.top="
          column !== cutStringOnMiddle(column) ? { value: column, showDelay: 400 } : undefined
        "
      >
        {{ cutStringOnMiddle(column) }}
      </span>
      <div class="column-header-icons">
        <component
          :is="currentColumnTypeIcon"
          width="16"
          height="16"
          color="var(--p-icon-muted-color)"
        />
        <component
          v-if="roleBadge"
          :is="roleBadge.icon"
          v-tooltip.top="roleBadge.label"
          :data-testid="`role-badge-${roleBadge.testId}`"
          width="16"
          height="16"
          :color="roleBadge.color"
        />
      </div>
    </div>
    <LuiMenu :model="menuItems">
      <template #trigger>
        <LuiButton
          severity="secondary"
          rounded
          variant="text"
          :aria-label="'Options for ' + column"
          :data-testid="`forecast-menu-${column}`"
          style="width: 30px; height: 31px"
        >
          <template #icon><EllipsisVertical :size="14" /></template>
        </LuiButton>
      </template>
      <template #item="{ item }">
        <component
          :is="item.icon"
          :size="14"
          :color="item.icon === Target ? TARGET_COLOR : DATE_COLOR"
        />
        {{ item.label }}
      </template>
    </LuiMenu>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, LuiMenu, type MenuItem } from '@luml/lui'
import {
  CalendarCheck,
  CalendarClock,
  CalendarFold,
  CaseUpper,
  EllipsisVertical,
  Hash,
  Layers,
  Target,
} from '@lucide/vue'
import { computed } from 'vue'
import type { ColumnType } from '@/hooks/useDataTable'
import type { ForecastColumnRole } from '@/hooks/useForecastSetup'
import { cutStringOnMiddle } from '@/helpers/helpers'

type Props = {
  column: string
  columnType: ColumnType
  role: ForecastColumnRole
}
type Emits = {
  setDate: [column: string]
  setTarget: [column: string]
  toggleAux: [column: string]
  toggleKnownFuture: [column: string]
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const DATE_COLOR = 'var(--p-primary-color)'
const TARGET_COLOR = 'var(--p-message-error-color)'
const AUX_COLOR = 'var(--p-primary-color)'

const roleBadge = computed(() => {
  switch (props.role) {
    case 'date':
      return { icon: CalendarCheck, color: DATE_COLOR, label: 'Date column', testId: 'date' }
    case 'target':
      return { icon: Target, color: TARGET_COLOR, label: 'Target', testId: 'target' }
    case 'aux':
      return { icon: Layers, color: AUX_COLOR, label: 'Auxiliary', testId: 'aux' }
    case 'known_future':
      return {
        icon: CalendarClock,
        color: AUX_COLOR,
        label: 'Known future',
        testId: 'known-future',
      }
    default:
      return null
  }
})

const menuItems = computed<MenuItem[]>(() => {
  const { role } = props
  const items: MenuItem[] = []

  // The date and target columns offer the opposite role, which swaps the two
  // (see useForecastSetup): without it these roles could only be moved by
  // reassigning them from some other column's menu.
  if (role === 'date') {
    items.push({
      label: 'Set as target',
      icon: Target,
      command: () => emit('setTarget', props.column),
    })
  } else if (role === 'target') {
    items.push({
      label: 'Set as date column',
      icon: CalendarCheck,
      command: () => emit('setDate', props.column),
    })
  } else {
    items.push({
      label: 'Set as date column',
      icon: CalendarCheck,
      command: () => emit('setDate', props.column),
    })
    items.push({
      label: 'Set as target',
      icon: Target,
      command: () => emit('setTarget', props.column),
    })
    items.push({
      label: role === null ? 'Set as auxiliary' : 'Remove auxiliary',
      icon: Layers,
      command: () => emit('toggleAux', props.column),
    })
  }
  if (role === 'aux' || role === 'known_future') {
    items.push({
      label: role === 'aux' ? 'Mark as known-future' : 'Unmark known-future',
      icon: CalendarClock,
      command: () => emit('toggleKnownFuture', props.column),
    })
  }

  return items
})

const currentColumnTypeIcon = computed(() => {
  if (props.columnType === 'number') return Hash
  else if (props.columnType === 'date') return CalendarFold
  else return CaseUpper
})
</script>

<style scoped>
.column-header {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.column-header-title {
  display: flex;
  align-items: center;
  gap: 4px;
  color: var(--p-datatable-header-color);
  font-weight: var(--p-datatable-column-title-font-weight);
}

.column-header-icons {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
