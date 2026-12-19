<template>
  <LuiDrawer v-model:visible="visible" :icon="PencilIcon" :title="dialogTitle" max-width="420px">
    <AnnotationForm
      v-if="data"
      :id="formId"
      :data="data"
      :is-edit="true"
      :existing-names="existingNames"
      @submit="onSubmit"
    />
    <template #footer>
      <LuiButton class="cancel" severity="secondary" variant="outlined" @click="onCancel">
        Cancel
      </LuiButton>
      <LuiButton type="submit" :form="formId" severity="primary" :loading="loading"
        >Apply changes</LuiButton
      >
    </template>
  </LuiDrawer>
</template>

<script setup lang="ts">
import type { Annotation, UpdateAnnotationPayload } from './annotations.interface'
import { PencilIcon } from '@lucide/vue'
import { LuiButton, LuiDrawer, useToast } from '@luml/lui'
import { useAnnotationsStore } from '@/store/annotations'
import { computed, ref, useId } from 'vue'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import AnnotationForm from './form/AnnotationForm.vue'

interface Props {
  artifactId: string
  data: Annotation | null
  type: 'eval' | 'span'
  existingNames: string[]
  datasetId?: string
}

const props = defineProps<Props>()

const annotationsStore = useAnnotationsStore()

const toast = useToast()

const formId = useId()
const visible = defineModel<boolean>('visible', { default: false })

const loading = ref(false)

const dialogTitle = computed(() => {
  return `EDIT ${props.data?.name}`
})

async function onSubmit(data: UpdateAnnotationPayload): Promise<void> {
  if (loading.value) return
  loading.value = true
  try {
    if (!props.data) {
      throw new Error('Annotation data not found')
    }
    if (props.type === 'eval') {
      if (!props.datasetId) {
        throw new Error('Dataset ID is required')
      }
      await annotationsStore.updateEvalAnnotation(
        props.artifactId,
        props.datasetId,
        props.data.id,
        {
          value: data.value,
          rationale: data.rationale,
        },
      )
    } else {
      await annotationsStore.updateSpanAnnotation(props.artifactId, props.data.id, {
        value: data.value,
        rationale: data.rationale,
      })
    }
    visible.value = false
    toast.add(simpleSuccessToast('Annotation updated successfully'))
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error)))
  } finally {
    loading.value = false
  }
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
