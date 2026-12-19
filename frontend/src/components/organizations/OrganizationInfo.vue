<template>
  <div class="info">
    <LuiAvatar size="large" :label="avatarLabel" class="avatar" />
    <div class="name">{{ organizationStore.currentOrganization?.name }}</div>
    <LuiButton severity="secondary" variant="text" @click="visible = true" class="edit-button">
      <template #icon>
        <PenLine :size="14" />
      </template>
    </LuiButton>
    <div class="id-row" v-if="organizationStore.currentOrganization?.id">
      <UiId :id="organizationStore.currentOrganization.id" variant="button"></UiId>
    </div>
    <UiDialogRight v-model:visible="visible" :icon="UserCog" title="Organization settings">
      <div class="dialog-content">
        <LuiAvatar size="xlarge" :label="avatarLabel" />
        <form id="editOrganizationForm" @submit="onFormSubmit" class="body">
          <label for="name" class="label">Name</label>
          <LuiInput
            v-model="name"
            v-bind="nameAttrs"
            :invalid="!!errors.name"
            name="name"
            id="name"
            class="input"
          />
        </form>
      </div>
      <template #footer>
        <div class="organization-edit-footer">
          <LuiButton type="submit" form="editOrganizationForm">Save changes</LuiButton>
        </div>
      </template>
    </UiDialogRight>
  </div>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import { computed, ref, watch } from 'vue'
import { useForm } from 'vee-validate'
import { z } from 'zod'
import { PenLine, UserCog } from '@lucide/vue'
import { useOrganizationStore } from '@/stores/organization'
import { LuiAvatar, LuiButton, useToast, LuiInput, validateAfterBlur } from '@luml/lui'
import UiId from '../ui/UiId.vue'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import UiDialogRight from '@/components/ui/dialogs/UiDialogRight.vue'

const organizationStore = useOrganizationStore()
const toast = useToast()

const { defineField, errors, handleSubmit, resetForm } = useForm({
  initialValues: { name: '' },
  validationSchema: z.object({ name: z.string().min(3).max(100) }),
})
const [name, nameAttrs] = defineField('name', validateAfterBlur)

const visible = ref(false)
const avatarLabel = computed(() => {
  return organizationStore.currentOrganization?.name.charAt(0).toUpperCase()
})

const onFormSubmit = handleSubmit(async (values): Promise<void> => {
  const payload = {
    logo: organizationStore.currentOrganization?.logo,
    name: values.name,
  }
  try {
    if (!organizationStore.currentOrganization) throw new Error('Current organization not found')
    await organizationStore.updateOrganization(organizationStore.currentOrganization.id, payload)
    toast.add(simpleSuccessToast('All changes have been saved.'))
    visible.value = false
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Could not update organization')))
  }
})

watch([visible, () => organizationStore.currentOrganization], ([open, organization]) => {
  if (open) resetForm({ values: { name: organization?.name ?? '' } })
})
</script>

<style scoped>
.info {
  display: flex;
  align-items: center;
  gap: 12px;
}
.avatar {
  flex: 0 0 auto;
}
.edit-button {
  flex: 0 0 auto;
}
.popup-title {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 16px;
  text-transform: uppercase;
  font-weight: 500;
}
.popup-title-icon {
  color: var(--p-primary-500);
}
.name {
  font-size: 24px;
  font-weight: 500;
  line-height: 1.25;
}
.id-row {
  margin-left: auto;
}

.body {
  padding-top: 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.label {
  font-weight: 500;
}
.organization-edit-footer {
  display: flex;
  justify-content: flex-end;
  width: 100%;
  margin-top: auto;
}
@media (max-width: 768px) {
  .name {
    font-size: 16px;
  }
}
</style>
