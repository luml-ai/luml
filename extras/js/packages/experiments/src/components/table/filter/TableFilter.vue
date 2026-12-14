<template>
  <div class="table-filter">
    <LuiPopover v-model:open="isOpen" :arrow="false" aria-label="Filters" @show="emit('open')">
      <template #trigger>
        <LuiButton severity="secondary" variant="outlined" size="small" :disabled="disabled">
          <Filter :size="14" />
          <span>Filters</span>
          <component :is="buttonIcon" :size="14" />
          <LuiBadge v-if="count" class="count" :value="count" />
        </LuiButton>
      </template>
      <div class="content">
        <div v-if="items.length" class="items">
          <template v-for="(item, i) in items" :key="item.id">
            <TableFilterItem
              v-model="items[i]!"
              :fields="filteredFields"
              :errors="itemsErrors[i]"
              :remove-available="items.length > 1"
              @remove="removeFilter(item.id)"
              @blur="touched.add(item.id + '.' + $event)"
              @clear-errors="globalErrors.delete(item.id)"
            />
          </template>
        </div>
        <div v-else class="empty">Filters list is empty</div>
        <div>
          <LuiButton severity="secondary" variant="outlined" @click="addFilterItem">
            <Plus :size="14" />
            <span>Add filter</span>
          </LuiButton>
        </div>
      </div>
      <div class="footer">
        <LuiButton severity="secondary" variant="outlined" @click="clear">
          <FilterX :size="14" />
          Clear all
        </LuiButton>
        <LuiButton severity="secondary" @click="apply">Apply</LuiButton>
      </div>
    </LuiPopover>
  </div>
</template>

<script setup lang="ts">
import {
  type FilterEmits,
  type FilterItem,
  type FilterItemsErrors,
  type FilterProps,
} from './filter.interface'
import type { ValidateResponseItem } from '@/interfaces/interfaces'
import { computed, onBeforeMount, ref } from 'vue'
import { LuiButton, LuiBadge, LuiPopover, useToast } from '@luml/lui'
import { Filter, ChevronDown, ChevronUp, Plus, FilterX } from '@lucide/vue'
import { v4 as uuidv4 } from 'uuid'
import { formSchema } from './filter.const'
import { showReadErrorToast } from '@/lib/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import TableFilterItem from './TableFilterItem.vue'

const toast = useToast()

const props = defineProps<FilterProps>()

const emit = defineEmits<FilterEmits>()

const isOpen = ref(false)

const items = ref<FilterItem[]>([])

const touched = ref(new Set<string>())
const globalErrors = ref(new Map<string, string>())
const validation = computed(() => formSchema.safeParse({ items: items.value }))
const itemsErrors = computed<FilterItemsErrors>(() =>
  items.value.map((item, index) => {
    const errors: Record<string, string> = {}
    const global = globalErrors.value.get(item.id)
    if (global) errors.global = global
    for (const issue of validation.value.error?.issues ?? []) {
      const [, row, field] = issue.path
      if (row === index && typeof field === 'string' && touched.value.has(item.id + '.' + field)) {
        errors[field] = issue.message
      }
    }
    return errors
  }),
)

const filteredFields = computed(() => {
  return props.fields.filter((field) => field.type !== 'unknown')
})

const buttonIcon = computed(() => {
  return isOpen.value ? ChevronUp : ChevronDown
})

async function apply(): Promise<void> {
  const isValid = await validate()
  if (!isValid) return
  emit('apply', items.value)
  isOpen.value = false
}

function addFilterItem() {
  items.value.push({
    id: uuidv4(),
    field: '',
    operator: null,
    value: '',
  })
}

function removeFilter(id: string) {
  items.value = items.value.filter((item) => item.id !== id)
}

function setGlobalErrors(results: ValidateResponseItem[]): void {
  results.forEach((result, index) => {
    const item = items.value[index]
    if (item && !result.valid && result.error) globalErrors.value.set(item.id, result.error)
  })
}

async function validate(): Promise<boolean> {
  globalErrors.value.clear()
  for (const item of items.value) {
    for (const field of ['field', 'operator', 'value']) touched.value.add(item.id + '.' + field)
  }
  return validation.value.success && asyncValidate()
}

async function asyncValidate() {
  if (!props.asyncValidateCallback) return true
  try {
    const results = await props.asyncValidateCallback(items.value)
    const hasErrors = results.some((result) => !result.valid)
    if (!hasErrors) return true
    setGlobalErrors(results)
    return false
  } catch (error) {
    showReadErrorToast(toast, error, getErrorMessage(error, 'Failed to validate filters'))
    return false
  }
}

function clear(): void {
  touched.value.clear()
  globalErrors.value.clear()
  items.value = []
  emit('apply', [])
  isOpen.value = false
}

onBeforeMount(() => {
  addFilterItem()
})
</script>

<style scoped>
.table-filter {
  position: relative;
  z-index: 10;
}

.count {
  position: absolute;
  top: 0;
  right: 0;
  transform: translate(50%, -50%);
}

.content {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 20px;
  width: 514px;
}

.empty {
  font-size: 14px;
  color: var(--p-text-muted-color);
}

.items {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.footer {
  display: flex;
  justify-content: flex-end;
  gap: 7px;
}
</style>
