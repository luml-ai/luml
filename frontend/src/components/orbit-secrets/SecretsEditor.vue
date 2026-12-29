<template>
  <UiDialogRight
    :visible="props.visible"
    :icon="Bolt"
    title="Secret settings"
    :footer-actions="footerActions"
    @update:visible="emit('update:visible', $event)"
  >
    <form id="secret-edit-form" class="form" novalidate @submit="onSubmit">
      <LuiField v-slot="{ field }" name="name" class="form-item">
        <label for="name" class="label">Name</label>
        <LuiInput v-bind="field" id="name" fluid />
      </LuiField>

      <LuiField v-slot="{ field }" name="value" class="form-item">
        <label for="value" class="label">Secret key</label>
        <LuiInput
          v-bind="field"
          id="value"
          type="password"
          toggle-mask
          fluid
          :placeholder="props.secret?.id ? SECRET_MASK : undefined"
          :key="props.secret?.id"
        />
      </LuiField>

      <LuiField v-slot="{ field }" name="tags" class="form-item">
        <label for="tags" class="label">Tags</label>
        <LuiTagsInput
          v-bind="field"
          id="tags"
          :key="props.secret?.id"
          placeholder="Type to add tags"
          :items="secretsStore.existingTags"
          searchable
        />
      </LuiField>
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import { computed, nextTick, ref, watch } from 'vue'
import { LuiField, LuiInput, LuiTagsInput, useToast, useConfirm } from '@luml/lui'
import { useForm } from 'vee-validate'
import { Bolt } from '@lucide/vue'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { updateSecretSchema } from '@/utils/forms/schemas'
import { useSecretsStore } from '@/stores/orbit-secrets'
import { useOrbitsStore } from '@/stores/orbits'
import type { OrbitSecret, UpdateSecretPayload } from '@/lib/api/orbit-secrets/interfaces'
import { deleteSecretConfirmation } from '@/constants/confirm'
import UiDialogRight, { type FooterActions } from '../ui/dialogs/UiDialogRight.vue'
import { SECRET_MASK } from './secretMask'

interface Props {
  visible: boolean
  deleteAvailable?: boolean
  secret?: OrbitSecret | null
}

const props = defineProps<Props>()
const emit = defineEmits<{ 'update:visible': [visible: boolean] }>()

const secretsStore = useSecretsStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()

const emptySecret = { name: '', value: '', tags: [] as string[] }
const { handleSubmit, resetForm, isSubmitting } = useForm({
  validationSchema: updateSecretSchema,
  initialValues: emptySecret,
})

const loadedSecretId = ref<string | null>(null)
const canSave = computed(
  () => props.visible && !!props.secret?.id && loadedSecretId.value === props.secret.id,
)

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: props.deleteAvailable
      ? {
          props: {
            label: 'Delete key',
            severity: 'warn',
            variant: 'outlined',
            loading: deleteLoading.value,
            onClick: onComponentDelete,
          },
        }
      : undefined,
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'secret-edit-form',
        loading: isSubmitting.value,
        disabled: !canSave.value,
      },
    },
  }
})

watch(
  [() => props.secret?.id, () => props.visible],
  async ([secretId, visible], _, onCleanup) => {
    loadedSecretId.value = null
    resetForm({ values: emptySecret })

    let current = true
    onCleanup(() => {
      current = false
    })
    if (!visible || !secretId) return

    // wait for both props to settle before starting one request per open
    await nextTick()
    if (!current) return

    const orbit = orbitsStore.currentOrbitDetails
    if (!orbit?.organization_id || !orbit?.id) return

    try {
      const fullSecret = await secretsStore.getSecretById(orbit.organization_id, orbit.id, secretId)
      if (!current || !fullSecret || fullSecret.id !== secretId) return

      resetForm({
        values: {
          name: fullSecret.name || '',
          value: fullSecret.value || '',
          tags: fullSecret.tags ? [...fullSecret.tags] : [],
        },
      })
      loadedSecretId.value = secretId
    } catch {
      if (current) toast.add(simpleErrorToast('Failed to load secret details'))
    }
  },
  { immediate: true, flush: 'sync' },
)

const deleteLoading = ref(false)

function getRequestInfo(): { organizationId: string; orbitId: string } | undefined {
  const orbit = orbitsStore.currentOrbitDetails
  if (orbit?.organization_id && orbit?.id) {
    return { organizationId: orbit.organization_id, orbitId: orbit.id }
  }
}

const onSubmit = handleSubmit(async (formData) => {
  if (!props.secret || !canSave.value) return
  try {
    const req = getRequestInfo()
    if (!req) throw new Error('Orbit info is missing')

    const updatePayload: UpdateSecretPayload = {
      id: props.secret.id,
      name: formData.name?.trim() || props.secret.name || '',
      tags: formData.tags,
    }

    if (formData.value?.trim()) {
      updatePayload.value = formData.value.trim()
    }

    await secretsStore.updateSecret(req.organizationId, req.orbitId, updatePayload)
    toast.add(simpleSuccessToast('Secret updated successfully'))
    emit('update:visible', false)
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to update secret')))
  }
})

const confirm = useConfirm()

function onComponentDelete(): void {
  if (!props.deleteAvailable) return
  confirm.require({
    ...deleteSecretConfirmation,
    accept: async () => {
      await onDelete()
    },
  })
}

async function onDelete(): Promise<void> {
  if (!props.deleteAvailable || !props.secret) return
  try {
    deleteLoading.value = true
    const req = getRequestInfo()
    if (!req) throw new Error('Orbit info is missing')

    await secretsStore.deleteSecret(req.organizationId, req.orbitId, props.secret.id)
    toast.add(simpleSuccessToast('Secret deleted successfully'))
    emit('update:visible', false)
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to delete secret')))
  } finally {
    deleteLoading.value = false
  }
}
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.form-item {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.label {
  font-weight: 400;
  align-self: flex-start;
}

.footer-actions {
  display: flex;
  justify-content: space-between;
  width: 100%;
}

.dialog-title {
  text-transform: uppercase;
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 16px;
  font-weight: 500;
}
</style>
