<template>
  <Button
    :disabled="!!organizationStore.readOnlyReason"
    v-tooltip.top="organizationStore.readOnlyReason ?? inviteButtonTooltip"
    @click="visible = true"
  >
    <span>Invite member</span>
    <Plus :size="14" />
  </Button>
  <Dialog
    v-model:visible="visible"
    modal
    header="Invite member"
    :draggable="false"
    style="width: 604px"
    :pt="dialogPT"
  >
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
        <Form
          id="createInviteForm"
          :initialValues
          :resolver
          v-slot="{ email }"
          :validateOnValueUpdate="false"
          @submit="onFormSubmit"
          class="form"
        >
          <div class="form-field">
            <InputText
              name="email"
              placeholder="Email"
              class="form-input"
              :invalid="email?.invalid"
            />
            <div v-if="email?.invalid" class="error-message">
              Please enter a valid email address
            </div>
          </div>
          <Select
            :options="roleOptions"
            option-label="label"
            option-value="value"
            name="role"
            class="form-select"
          ></Select>
        </Form>
      </div>
    </div>
    <template #footer>
      <Button
        type="submit"
        :disabled="loading || isMemberLimitExceeded"
        :loading="loading"
        form="createInviteForm"
        >Invite</Button
      >
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import { computed, ref } from 'vue'
import { Button, Dialog, InputText, Select, useToast } from 'primevue'
import { Plus } from '@lucide/vue'
import { zodResolver } from '@primevue/forms/resolvers/zod'
import { Form, type FormSubmitEvent } from '@primevue/forms'
import { z } from 'zod'
import { OrganizationRoleEnum } from './organization.interfaces'
import { useInvitationsStore } from '@/stores/invitations'
import { useOrganizationStore } from '@/stores/organization'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'

const INITIAL_ROLE = OrganizationRoleEnum.member
const memberLimitMessage =
  'The organization has no free member slots. Cancel pending invites or upgrade to invite more people.'

const dialogPT = {
  root: {
    style: 'padding: 18px;',
  },
  header: {
    style: 'font-size: 20px; font-weight: 600; text-transform: uppercase; padding-bottom: 12px;',
  },
}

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

const initialValues = ref({ email: '', role: INITIAL_ROLE })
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

const resolver = zodResolver(
  z.object({
    email: z.string().email().max(254),
    role: z.string().min(1),
  }),
)

const visible = ref(false)
const loading = ref(false)

async function onFormSubmit({ values, valid }: FormSubmitEvent) {
  if (!valid || isMemberLimitExceeded.value) return
  loading.value = true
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
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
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
