<template>
  <UiDialogRight
    :visible="props.visible"
    :icon="Bolt"
    title="Secret settings"
    :footer-actions="footerActions"
    @update:visible="emit('update:visible', $event)"
  >
    <Form
      id="secret-edit-form"
      :initial-values="formData"
      :resolver="updateSecretResolver"
      @submit="onSubmit"
      class="form"
      validate-on-submit
    >
      <div class="form-item">
        <label for="name" class="label">Name</label>
        <InputText v-model="formData.name" id="name" name="name" fluid />
      </div>

      <div class="form-item">
        <label for="value" class="label">Secret key</label>
        <Password
          v-model="formData.value"
          id="value"
          name="value"
          :feedback="false"
          toggleMask
          fluid
          :placeholder="props.secret?.id ? SECRET_MASK : undefined"
          :key="props.secret?.id"
        />
      </div>

      <div class="form-item">
        <label for="tags" class="label">Tags</label>
        <AutoComplete
          v-model="formData.tags"
          id="tags"
          name="tags"
          placeholder="Type to add tags"
          fluid
          multiple
          :suggestions="autocompleteItems"
          @complete="searchTags"
        />
      </div>
    </Form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import { computed, nextTick, ref, watch } from 'vue'
import { InputText, AutoComplete, Password, useToast, useConfirm } from 'primevue'
import { Form, type FormSubmitEvent } from '@primevue/forms'
import { Bolt } from '@lucide/vue'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { updateSecretResolver } from '@/utils/forms/resolvers'
import { useSecretsStore } from '@/stores/orbit-secrets'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import type { OrbitSecret, UpdateSecretPayload } from '@/lib/api/orbit-secrets/interfaces'
import type { AutoCompleteCompleteEvent } from 'primevue'
import { deleteSecretConfirmation } from '@/lib/primevue/data/confirm'
import UiDialogRight, { type FooterActions } from '../ui/dialogs/UiDialogRight.vue'
import { SECRET_MASK } from './secretMask'

interface Props {
  visible: boolean
  deleteAvailable?: boolean
  secret?: OrbitSecret | null
}

const props = defineProps<Props>()
const emit = defineEmits(['update:visible'])

const secretsStore = useSecretsStore()
const orbitsStore = useOrbitsStore()
const organizationStore = useOrganizationStore()
const toast = useToast()

const formData = ref<UpdateSecretPayload>({
  id: '',
  name: '',
  value: '',
  tags: [],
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
        loading: updateLoading.value,
        disabled: !canSave.value || !!organizationStore.readOnlyReason,
      },
      tooltip: organizationStore.readOnlyReason,
    },
  }
})

watch(
  [() => props.secret?.id, () => props.visible],
  async ([secretId, visible], _, onCleanup) => {
    loadedSecretId.value = null
    formData.value = { id: '', name: '', value: '', tags: [] }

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

      formData.value = {
        id: fullSecret.id,
        name: fullSecret.name || '',
        value: fullSecret.value || '',
        tags: fullSecret.tags ? [...fullSecret.tags] : [],
      }
      loadedSecretId.value = secretId
    } catch {
      if (current) toast.add(simpleErrorToast('Failed to load secret details'))
    }
  },
  { immediate: true, flush: 'sync' },
)

const updateLoading = ref(false)
const deleteLoading = ref(false)

const existingTags = computed(() => secretsStore.existingTags)
const autocompleteItems = ref<string[]>([])

function searchTags(event: AutoCompleteCompleteEvent) {
  autocompleteItems.value = [
    event.query,
    ...existingTags.value.filter((tag) => tag.toLowerCase().includes(event.query.toLowerCase())),
  ]
}

function getRequestInfo() {
  const orbit = orbitsStore.currentOrbitDetails
  if (orbit?.organization_id && orbit?.id) {
    return { organizationId: orbit.organization_id, orbitId: orbit.id }
  }
}

async function onSubmit({ valid }: FormSubmitEvent) {
  if (!valid || !props.secret || !canSave.value) return
  try {
    updateLoading.value = true
    const req = getRequestInfo()
    if (!req) throw new Error('Orbit info is missing')

    const updatePayload: UpdateSecretPayload = {
      id: props.secret.id,
      name: formData.value.name?.trim() || props.secret.name || '',
      tags: formData.value.tags,
    }

    if (formData.value.value?.trim()) {
      updatePayload.value = formData.value.value.trim()
    }

    await secretsStore.updateSecret(req.organizationId, req.orbitId, updatePayload)
    toast.add(simpleSuccessToast('Secret updated successfully'))
    emit('update:visible', false)
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to update secret')))
  } finally {
    updateLoading.value = false
  }
}

const confirm = useConfirm()

function onComponentDelete() {
  if (!props.deleteAvailable) return
  confirm.require({
    ...deleteSecretConfirmation,
    accept: async () => {
      await onDelete()
    },
  })
}

async function onDelete() {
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
