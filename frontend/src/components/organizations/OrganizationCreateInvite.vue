<template>
  <LuiButton
    :disabled="!!organizationStore.readOnlyReason"
    v-tooltip.top="organizationStore.readOnlyReason ?? inviteButtonTooltip"
    @click="visible = true"
  >
    <span>Invite member</span>
    <Plus :size="14" />
  </LuiButton>
  <LuiDialog
    v-model:visible="visible"
    @hide="resetForm()"
    style="width: 604px; padding: 24px; --p-dialog-header-padding: 12px"
  >
    <template #header><span class="dialog-title">Invite member</span></template>
    <div class="dialog-content">
      <p class="dialog-text">Organization collaborators have access to specific orbits.</p>
      <div class="body">
        <h3 class="body-title">Email invite</h3>
        <p class="body-description">
          Enter the email and role to invite a new member to your organization.
        </p>
        <p v-if="isMemberLimitExceeded" class="error-message limit-message" role="status">
          {{ memberLimitMessage }}
        </p>
        <form id="createInviteForm" @submit="onFormSubmit" class="form">
          <div class="form-field">
            <LuiInput
              v-model="email"
              v-bind="emailAttrs"
              name="email"
              placeholder="Email"
              class="form-input"
              :invalid="!!errors.email"
            />
            <LuiFieldError
              :message="errors.email && 'Please enter a valid email address'"
              class="error-message"
            />
          </div>
          <LuiSelect v-model="role" :options="roleOptions" name="role" class="form-select" />
        </form>
      </div>
    </div>
    <template #footer>
      <LuiButton
        type="submit"
        :disabled="loading || isMemberLimitExceeded"
        :loading="loading"
        form="createInviteForm"
        >Invite</LuiButton
      >
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import { computed, ref } from 'vue'
import {
  LuiButton,
  LuiDialog,
  LuiInput,
  LuiSelect,
  useToast,
  LuiFieldError,
  validateAfterBlur,
} from '@luml/lui'
import { Plus } from '@lucide/vue'
import { useForm } from 'vee-validate'
import { z } from 'zod'
import { OrganizationRoleEnum } from './organization.interfaces'
import { useInvitationsStore } from '@/stores/invitations'
import { useOrganizationStore } from '@/stores/organization'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'

const INITIAL_ROLE = OrganizationRoleEnum.member
const memberLimitMessage =
  'The organization has no free member slots. Cancel pending invites or upgrade to invite more people.'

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
  isOwner: boolean
}

const props = defineProps<Props>()

const invitationsStore = useInvitationsStore()
const organizationStore = useOrganizationStore()
const toast = useToast()

const roleOptions = computed(() =>
  props.isOwner ? OPTIONS : OPTIONS.filter((option) => option.value !== OrganizationRoleEnum.admin),
)

const isMemberLimitExceeded = computed(() => {
  if (!organizationStore.organizationDetails) return false
  return (
    organizationStore.organizationDetails.members_limit <=
    organizationStore.organizationDetails.members.length +
      organizationStore.organizationDetails.invites.length
  )
})

const inviteButtonTooltip = computed(() => {
  if (!isMemberLimitExceeded.value) return null
  return memberLimitMessage
})

const {
  defineField,
  errors,
  handleSubmit,
  isSubmitting: loading,
  resetForm,
} = useForm({
  initialValues: { email: '', role: INITIAL_ROLE },
  validationSchema: z.object({
    email: z.string().email().max(254),
    role: z.enum(OrganizationRoleEnum),
  }),
})
const [email, emailAttrs] = defineField('email', validateAfterBlur)
const [role] = defineField('role')
const visible = ref(false)

const onFormSubmit = handleSubmit(async (values): Promise<void> => {
  if (isMemberLimitExceeded.value) return
  try {
    if (!organizationStore.currentOrganization) throw new Error('Current organization not found')
    const invite = await invitationsStore.createInvite(organizationStore.currentOrganization.id, {
      email: values.email,
      role: values.role,
    })
    organizationStore.addInviteToCurrentOrganization(invite)
    visible.value = false
    toast.add(simpleSuccessToast('An email invitation was sent to the user.'))
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create invite')))
  }
})
</script>

<style scoped>
.dialog-title {
  font-size: 20px;
  font-weight: 600;
  text-transform: uppercase;
}
.dialog-text {
  color: var(--p-text-muted-color);
  margin-bottom: 28px;
}
.body {
  padding: 16px 12px;
  background: var(--p-content-background);
  border-radius: 4px;
}
.body-title {
  font-weight: 500;
  margin-bottom: 4px;
  font-size: 16px;
}
.body-description {
  font-size: 14px;
  color: var(--p-text-muted-color);
  margin-bottom: 16px;
}
.form {
  display: flex;
  gap: 13px;
  align-items: flex-start;
}
.form-input {
  width: 100%;
}
.form-field {
  flex: 1 1 auto;
}
.form-select {
  flex: 0 0 160px;
}
.error-message {
  color: var(--p-red-500);
  font-size: 12px;
  margin-top: 4px;
}
.limit-message {
  margin-top: 0;
  margin-bottom: 16px;
}
@media (max-width: 768px) {
  .form {
    flex-direction: column;
  }
  .form-select {
    flex: 0 0 auto;
  }
}
</style>
