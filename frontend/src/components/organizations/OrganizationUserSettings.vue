<template>
  <LuiButton severity="secondary" variant="text" @click="visible = true">
    <template #icon>
      <Bolt :size="14" />
    </template>
  </LuiButton>
  <UiDialogRight
    v-model:visible="visible"
    :icon="UserCog"
    title="User settings"
    :footer-actions="footerActions"
  >
    <div class="dialog-content">
      <div class="user-info">
        <LuiAvatar
          :label="member.user.photo ? undefined : (member.user.full_name || member.user.email)[0]"
          shape="circle"
          size="xlarge"
          :image="member.user.photo"
        />
        <div>
          <div class="user-name">{{ member.user.full_name || member.user.email }}</div>
          <div v-if="member.user.full_name" class="user-email">{{ member.user.email }}</div>
        </div>
      </div>
      <form id="editOrganizationForm" @submit="onFormSubmit" class="body">
        <label for="role" class="label">Role</label>
        <LuiSelect v-model="role" :options="roleOptions" name="role" id="role" fluid />
      </form>
    </div>
  </UiDialogRight>
</template>

<script setup lang="ts">
import type { Member } from '@/lib/api/api.interfaces'
import { computed, ref, watch } from 'vue'
import { LuiButton, LuiAvatar, LuiSelect, useConfirm, useToast } from '@luml/lui'
import { useOrganizationStore } from '@/stores/organization'
import { Bolt, UserCog } from '@lucide/vue'
import { OrganizationRoleEnum } from './organization.interfaces'
import { useForm } from 'vee-validate'
import { z } from 'zod'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { removeOrganizationUserConfirmOptions } from '@/constants/confirm'
import { getErrorMessage } from '@/helpers/helpers'
import UiDialogRight, { type FooterActions } from '../ui/dialogs/UiDialogRight.vue'

const OPTIONS = [
  {
    label: 'Admin',
    value: OrganizationRoleEnum.admin,
  },
  {
    label: 'Member',
    value: OrganizationRoleEnum.member,
  },
]

type Props = {
  member: Member
  isOwner: boolean
}

const props = defineProps<Props>()

const roleOptions = computed(() =>
  props.isOwner ? OPTIONS : OPTIONS.filter((option) => option.value !== OrganizationRoleEnum.admin),
)

const organizationStore = useOrganizationStore()
const confirm = useConfirm()
const toast = useToast()

const visible = ref(false)
const loading = ref(false)
const { defineField, handleSubmit, resetForm } = useForm({
  initialValues: { role: props.member.role },
  validationSchema: z.object({ role: z.enum(OrganizationRoleEnum) }),
})
const [role] = defineField('role')

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: {
      props: {
        label: 'Delete user',
        severity: 'warn',
        variant: 'outlined',
        disabled: loading.value,
        onClick: onDelete,
      },
    },
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'editOrganizationForm',
        loading: loading.value,
      },
    },
  }
})

const onFormSubmit = handleSubmit(async (values): Promise<void> => {
  try {
    visible.value = false
    loading.value = true
    await organizationStore.updateMember(props.member.organization_id, props.member.id, {
      role: values.role,
    })
    toast.add(simpleSuccessToast('User role has been updated.'))
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to update user')))
  } finally {
    loading.value = false
  }
})
function onDelete() {
  confirm.require(removeOrganizationUserConfirmOptions(deleteUser))
}
async function deleteUser() {
  try {
    visible.value = false
    loading.value = true
    await organizationStore.deleteMember(props.member.organization_id, props.member.id)
    toast.add(simpleSuccessToast('The user has been successfully removed.'))
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to delete member')))
  } finally {
    loading.value = false
  }
}

watch([visible, () => props.member.role], ([open, role]) => {
  if (open) resetForm({ values: { role } })
})
</script>

<style scoped>
.info {
  display: flex;
  align-items: center;
  gap: 12px;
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
.user-info {
  display: flex;
  gap: 12px;
  align-items: center;
  margin-bottom: 20px;
}
.user-name {
  margin-bottom: 4px;
}
.user-email {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.body {
  margin-bottom: 20px;
}
.label {
  display: inline-block;
  margin-bottom: 8px;
  font-weight: 500;
}
</style>
