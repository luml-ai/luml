<template>
  <form class="form" novalidate @submit="onSubmit">
    <LuiField v-slot="{ field }" name="type" label="Annotation type">
      <LuiSegmentedControl v-bind="field" :options="TYPE_OPTIONS" :disabled="isEdit">
        <template #default="{ option }">
          <component
            :is="TYPE_ICONS[option.value as AnnotationKind].icon"
            :color="TYPE_ICONS[option.value as AnnotationKind].iconColor"
            :size="16"
          />
          {{ option.label }}
        </template>
      </LuiSegmentedControl>
    </LuiField>
    <LuiField v-slot="{ field }" name="name" label="Annotation name">
      <LuiSelect
        v-if="nameOptions.length && !isEdit"
        v-bind="field"
        placeholder="Enter an annotation name"
        :options="nameOptions"
        editable
        searchable
        fluid
      />
      <LuiInput v-else v-bind="field" placeholder="Enter an annotation name" :disabled="isEdit" />
    </LuiField>
    <LuiField v-slot="{ field }" name="dataType" label="Data type">
      <LuiSelect
        v-bind="field"
        :options="DATA_TYPE_OPTIONS"
        :disabled="values.type === AnnotationKind.FEEDBACK || isEdit"
      />
    </LuiField>
    <AnnotationFormValue :type="values.dataType" />
    <LuiField v-slot="{ field }" name="rationale" label="Rationale">
      <LuiInput v-bind="field" placeholder="Enter a rationale" />
    </LuiField>
  </form>
</template>

<script setup lang="ts">
import { LuiField, LuiInput, LuiSegmentedControl, LuiSelect } from '@luml/lui'
import { useForm } from 'vee-validate'
import { computed, watch } from 'vue'
import { INITIAL_VALUES, SCHEMA, TYPE_OPTIONS, TYPE_ICONS, DATA_TYPE_OPTIONS } from './data'
import {
  AnnotationValueType,
  AnnotationKind,
  type Annotation,
  type AnnotationFormInterface,
} from '../annotations.interface'
import AnnotationFormValue from './AnnotationFormValue.vue'

interface Props {
  data?: Annotation
  isEdit?: boolean
  existingNames: string[]
}

const props = defineProps<Props>()
const emit = defineEmits<{ submit: [data: AnnotationFormInterface] }>()

const nameOptions = computed(() =>
  props.existingNames.map((name) => ({ label: name, value: name })),
)

const { values, setFieldValue, handleSubmit } = useForm({
  validationSchema: SCHEMA,
  initialValues: props.data
    ? {
        type: props.data.annotation_kind,
        name: props.data.name,
        dataType: props.data.value_type,
        value: props.data.value,
        rationale: props.data.rationale,
      }
    : INITIAL_VALUES,
})

watch(
  () => values.type,
  (type) => {
    if (type === AnnotationKind.FEEDBACK) setFieldValue('dataType', AnnotationValueType.BOOL)
  },
)

watch(
  () => values.dataType,
  (type) => {
    if (type === AnnotationValueType.BOOL) setFieldValue('value', true)
    else if (type === AnnotationValueType.STRING) setFieldValue('value', '')
    else if (type === AnnotationValueType.INT) setFieldValue('value', 0)
  },
)

const onSubmit = handleSubmit((data) => emit('submit', data))
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
