<template>
  <LuiDrawer v-model:visible="visible" :icon="PencilIcon" title="ADD ANNOTATION" max-width="420px">
    <AnnotationForm :id="formId" :existing-names="existingNames" @submit="onSubmit" />
    <template #footer>
      <LuiButton class="cancel" severity="secondary" variant="outlined" @click="onCancel">
        Cancel
      </LuiButton>
      <LuiButton type="submit" :form="formId" severity="primary" :loading="loading">
        <PlusIcon :size="14" />
        Add annotation
      </LuiButton>
    </template>
  </LuiDrawer>
</template>

<script setup lang="ts">
import type { AddAnnotationPayload, AnnotationFormInterface } from './annotations.interface'
import { PencilIcon, PlusIcon } from '@lucide/vue'
import { LuiButton, LuiDrawer } from '@luml/lui'
import { useId } from 'vue'
import AnnotationForm from './form/AnnotationForm.vue'

type Props = {
  loading: boolean
  existingNames: string[]
}

type Emits = {
  (event: 'submit', data: AddAnnotationPayload): void
}

defineProps<Props>()

const emit = defineEmits<Emits>()

const formId = useId()
const visible = defineModel<boolean>('visible', { default: false })

function onSubmit(data: AnnotationFormInterface): void {
  const payload: AddAnnotationPayload = {
    annotation_kind: data.type,
    value_type: data.dataType,
    rationale: data.rationale,
    name: data.name,
    value: data.value,
  }
  emit('submit', payload)
}

function onCancel(): void {
  visible.value = false
}
</script>

<style scoped>
.cancel {
  margin-right: auto;
}
</style>
