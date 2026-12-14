<template>
  <form class="wrapper" novalidate @submit="onFormSubmit">
    <LuiAvatar
      :label="userStore.getUserAvatar ? undefined : getUserFullName?.[0] || getUserEmail?.[0]"
      :image="userStore.getUserAvatar"
      shape="circle"
      size="xlarge"
      class="image-input"
    />
    <div class="inputs">
      <LuiField
        v-slot="{ field }"
        name="username"
        label="Name"
        floating
        :validate-on-value-update="false"
      >
        <LuiInput v-bind="field" fluid @focus="editingName = true" @blur="editingName = false">
          <template #suffix>
            <button
              type="button"
              class="field-action"
              :aria-label="editingName ? 'Clear name' : 'Edit name'"
              @mousedown.prevent
              @click="editName(field.id)"
            >
              <X v-if="editingName" :size="14" />
              <PencilLine v-else :size="14" />
            </button>
          </template>
        </LuiInput>
      </LuiField>
      <div class="input-wrapper">
        <LuiField v-slot="{ field }" name="email" label="Email" floating>
          <LuiInput v-bind="field" fluid readonly>
            <template v-if="!isUserLoggedWithSSO" #suffix>
              <button
                type="button"
                class="field-action"
                aria-label="Change email"
                @click="emit('showChangeEmail')"
              >
                <PencilLine :size="14" />
              </button>
            </template>
          </LuiInput>
        </LuiField>
        <small v-if="isUserLoggedWithSSO">Email is managed by your sign-in provider.</small>
      </div>
      <LuiField
        v-if="!isUserLoggedWithSSO"
        v-slot="{ field }"
        name="password"
        label="Password"
        floating
      >
        <LuiInput v-bind="field" fluid readonly>
          <template #suffix>
            <button
              type="button"
              class="field-action"
              aria-label="Change password"
              @click="emit('showChangePassword')"
            >
              <PencilLine :size="14" />
            </button>
          </template>
        </LuiInput>
      </LuiField>
    </div>
    <LuiMessage v-if="formResponseError" severity="error" size="small" variant="simple">
      {{ formResponseError }}
    </LuiMessage>
    <div class="footer">
      <LuiButton
        label="Delete account"
        severity="warn"
        variant="outlined"
        @click="isDeleteAccountVisible = true"
      />
      <LuiButton label="Save changes" type="submit" :disabled="userStore.isUserDisabled" />
    </div>
    <DeleteAccountModal v-model:show="isDeleteAccountVisible" />
  </form>
</template>

<script setup lang="ts">
import { LuiAvatar, LuiButton, LuiField, LuiInput, LuiMessage, useToast } from '@luml/lui'
import { PencilLine, X } from '@lucide/vue'
import { useForm } from 'vee-validate'
import { ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useUserStore } from '@/stores/user'
import { userSettingSchema } from '@/utils/forms/schemas'
import { userProfileUpdateSuccessToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import DeleteAccountModal from './DeleteAccountModal.vue'

const userStore = useUserStore()
const { getUserFullName, getUserEmail, isUserLoggedWithSSO } = storeToRefs(userStore)

const toast = useToast()

type Emits = {
  showChangeEmail: []
  showChangePassword: []
  close: []
}

const emit = defineEmits<Emits>()

const initialValues = {
  username: getUserFullName.value || '',
  email: getUserEmail.value,
  password: '••••••••',
}
const { handleSubmit, setFieldValue, values } = useForm({
  initialValues,
  validationSchema: userSettingSchema,
})
const editingName = ref(false)
const isDeleteAccountVisible = ref(false)
const formResponseError = ref('')

function editName(id: string): void {
  if (editingName.value) setFieldValue('username', '', false)
  else document.getElementById(id)?.focus()
}

const onFormSubmit = handleSubmit(async ({ username }): Promise<void> => {
  if (getUserFullName.value === username) {
    emit('close')
    return
  }

  try {
    const response = await userStore.updateUser({ full_name: username })

    toast.add(userProfileUpdateSuccessToast(response.detail))
    emit('close')
  } catch (e: unknown) {
    formResponseError.value = getErrorMessage(e, 'Form is invalid')
  }
})

watch(values, () => {
  formResponseError.value = ''
})
</script>

<style scoped>
.wrapper {
  display: flex;
  flex-direction: column;
}

.image-input {
  align-self: flex-start;
  margin-bottom: 24px;
}

.inputs {
  display: flex;
  flex-direction: column;
  gap: 24px;
  margin-bottom: 12px;
}

.field-action {
  display: flex;
  padding: 0;
  border: none;
  background: none;
  color: inherit;
  cursor: pointer;
}

.footer {
  padding-top: 32px;
  display: flex;
  justify-content: space-between;
}

.input-wrapper {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
</style>
