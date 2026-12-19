<template>
  <LuiDrawer
    v-model:visible="visible"
    :icon="Bolt"
    title="Satellite settings"
    :footer-actions="footerActions"
  >
    <div class="dialog-content">
      <form id="satellitesEditForm" novalidate @submit="onSubmit">
        <div class="fields">
          <LuiField v-slot="{ field }" name="name" class="field">
            <label :for="field.id" class="label">Name</label>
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
      </form>
    </div>
  </LuiDrawer>
  <SatelliteDelete
    v-if="canDelete"
    v-model:visible="deleteDialogVisible"
    :organization-id="organizationId"
    :orbit-id="orbitId"
    :satellite-id="props.data.id"
    :name="props.data.name"
  />
</template>

<script setup lang="ts">
import type { CreateSatellitePayload, Satellite } from '@/lib/api/satellites/interfaces'
import { LuiDrawer, type FooterActions, LuiField, LuiInput, LuiTextarea, useToast } from '@luml/lui'
import { Bolt } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { useForm } from 'vee-validate'
import { satellitesResolver } from '@/utils/forms/resolvers'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { useSatellitesStore } from '@/stores/satellites'
import { useOrbitsStore } from '@/stores/orbits'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { useRoute } from 'vue-router'
import SatelliteDelete from './SatelliteDelete.vue'
import { getErrorMessage } from '@/helpers/helpers'

type Props = {
  data: Satellite
}

const props = defineProps<Props>()

const toast = useToast()
const route = useRoute()
const satellitesStore = useSatellitesStore()
const orbitsStore = useOrbitsStore()
const canDelete = computed(
  () => !!orbitsStore.getCurrentOrbitPermissions?.satellite?.includes(PermissionEnum.delete),
)

const visible = defineModel<boolean>('visible')
const deleteDialogVisible = ref(false)
const loading = ref(false)
const { handleSubmit, resetForm } = useForm<CreateSatellitePayload>({
  validationSchema: satellitesResolver,
  initialValues: { name: '', description: '' },
})

const organizationId = computed(() => {
  const id = route.params.organizationId
  if (!id || Array.isArray(id)) throw new Error('Current organization was not found')
  return id
})
const orbitId = computed(() => {
  const id = route.params.id
  if (!id || Array.isArray(id)) throw new Error('Current orbit was not found')
  return id
})

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: canDelete.value
      ? {
          props: {
            label: 'Unpair satellite',
            severity: 'warn',
            variant: 'outlined',
            disabled: loading.value,
            onClick: () => {
              deleteDialogVisible.value = true
            },
          },
        }
      : undefined,
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'satellitesEditForm',
        disabled: loading.value,
      },
    },
  }
})
const onSubmit = handleSubmit(async (values) => {
  if (loading.value) return
  try {
    loading.value = true
    await satellitesStore.updateSatellite(
      organizationId.value,
      orbitId.value,
      props.data.id,
      values,
    )
    visible.value = false
    toast.add(simpleSuccessToast(`${props.data.name} updated successfully.`))
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to update satellite')))
  } finally {
    loading.value = false
  }
})

watch(
  visible,
  (open) => {
    if (open) resetForm({ values: { name: props.data.name, description: props.data.description } })
  },
  { immediate: true },
)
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
