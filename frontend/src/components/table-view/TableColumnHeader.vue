<template>
  <div class="column-header">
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
        <Target
          v-if="target && column === target"
          width="16"
          height="16"
          color="var(--p-message-error-color)"
        />
        <Blocks
          v-if="isGroup"
          v-tooltip.top="'Group column'"
          width="16"
          height="16"
          color="var(--p-primary-color)"
        />
        <template v-if="inputsOutputsColumns">
          <component
            v-if="inputsOutputsColumns.find((c) => c.name === column)?.variant === 'input'"
            :is="PROMPT_NODES_ICONS.input"
            :size="16"
            color="var(--p-primary-color)"
          ></component>
          <component
            v-if="inputsOutputsColumns.find((c) => c.name === column)?.variant === 'output'"
            :is="PROMPT_NODES_ICONS.output"
            :size="16"
            color="var(--p-primary-color)"
          ></component>
        </template>
      </div>
    </div>
    <LuiMenu v-if="showMenu && column !== target" :model="menuItems">
      <template #trigger>
        <LuiButton
          severity="secondary"
          rounded
          variant="text"
          :aria-label="'Column options for ' + column"
          style="width: 30px; height: 31px"
        >
          <template #icon><EllipsisVertical :size="14" /></template>
        </LuiButton>
      </template>
      <template #item="{ item }">
        <component
          :is="item.icon"
          :size="14"
          :color="item.icon === Target ? 'var(--p-message-error-color)' : 'var(--p-primary-color)'"
        />
        {{ item.label }}
      </template>
    </LuiMenu>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, LuiMenu, type MenuItem } from '@luml/lui'
import { PROMPT_NODES_ICONS } from '@/components/express-tasks/prompt-fusion/interfaces'
import { Blocks, CalendarFold, CaseUpper, Hash, Target, EllipsisVertical } from '@lucide/vue'
import { computed } from 'vue'
import type { ColumnType, PromptFusionColumn } from '@/hooks/useDataTable'
import { cutStringOnMiddle } from '@/helpers/helpers'

type Props = {
  column: string
  target?: string
  group?: string[]
  columnType: ColumnType
  showMenu: boolean
  inputsOutputsColumns?: PromptFusionColumn[]
}
type Emits = {
  setTarget: [column: string]
  changeGroup: [column: string]
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const isGroup = computed(() => props.group?.includes(props.column))
const menuItems = computed<MenuItem[]>(() => {
  const items: MenuItem[] = [
    {
      label: isGroup.value ? 'Remove from groups' : 'Set as group',
      icon: Blocks,
      command() {
        emit('changeGroup', props.column)
      },
    },
  ]

  if (!isGroup.value) {
    items.push({
      label: 'Set as target',
      icon: Target,
      command() {
        emit('setTarget', props.column)
      },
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
