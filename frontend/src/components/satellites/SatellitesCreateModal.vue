<template>
  <LuiDialog
    v-model:visible="visible"
    style="width: 500px; --p-dialog-header-padding: 28px; --p-dialog-title-font-size: 20px"
  >
    <template #header
      ><span style="text-transform: uppercase">Connect a new satellite</span></template
    >
    <form novalidate @submit="onSubmit">
      <div class="fields">
        <LuiField v-slot="{ field }" name="name" class="field">
          <label :for="field.id" class="label required">Name</label>
          <LuiInput v-bind="field" type="text" placeholder="Name your satellite" fluid />
        </LuiField>
        <LuiField v-slot="{ field }" name="description" class="field">
          <label :for="field.id" class="label">Description</label>
          <LuiTextarea
            v-bind="field"
            placeholder="Describe your satellite"
            fluid
            class="textarea"
          ></LuiTextarea>
        </LuiField>
      </div>
      <LuiButton label="Create" fluid rounded type="submit" :loading="loading"></LuiButton>
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import type {
  CreateSatellitePayload,
  CreateSatelliteResponse,
} from '@/lib/api/satellites/interfaces'
import { LuiDialog, LuiField, LuiInput, LuiButton, LuiTextarea, useToast } from '@luml/lui'
import { useForm } from 'vee-validate'
import { ref, watch } from 'vue'
import { useSatellitesStore } from '@/stores/satellites'
import { useRoute } from 'vue-router'
import { simpleErrorToast } from '@/constants/toasts'
import { satellitesResolver } from '@/utils/forms/resolvers'
import { getErrorMessage } from '@/helpers/helpers'

type Emits = {
  create: [CreateSatelliteResponse]
}

const emits = defineEmits<Emits>()

const visible = defineModel<boolean>('visible')

const satellitesStore = useSatellitesStore()
const route = useRoute()
const toast = useToast()

const { handleSubmit, resetForm } = useForm<CreateSatellitePayload>({
  validationSchema: satellitesResolver,
  initialValues: { name: '', description: '' },
})
const loading = ref(false)

const onSubmit = handleSubmit(async (values) => {
  if (loading.value) return
  const organizationIdParam = route.params.organizationId
  const orbitIdParam = route.params.id

  const organizationId =
    typeof organizationIdParam === 'string' ? organizationIdParam : organizationIdParam?.[0]
  const orbitId = typeof orbitIdParam === 'string' ? orbitIdParam : orbitIdParam?.[0]

  try {
    if (!organizationId) {
      throw new Error('Current organization was not found')
    }
    if (!orbitId) {
      throw new Error('Current orbit was not found')
    }
    loading.value = true
    const data = await satellitesStore.createSatellite(organizationId, orbitId, values)
    emits('create', data)
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e)))
  } finally {
    loading.value = false
  }
})

watch(visible, () => resetForm())
</script>

<style scoped>
.fields {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 28px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.textarea {
  height: 72px;
  resize: none;
}
</style>
