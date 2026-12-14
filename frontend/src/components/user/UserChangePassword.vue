<template>
  <form class="wrapper" novalidate @submit="onFormSubmit">
    <div class="inputs">
      <LuiField
        v-for="input in passwordInputs"
        :key="input.name"
        v-slot="{ field }"
        :name="input.name"
        :label="input.label"
        floating
        :validate-on-value-update="false"
      >
        <LuiInput
          v-bind="field"
          type="password"
          :autocomplete="input.autocomplete"
          toggle-mask
          fluid
        />
      </LuiField>
      <LuiMessage v-if="formResponseError" severity="error" size="small" variant="simple">
        {{ formResponseError }}
      </LuiMessage>
    </div>
    <div class="footer">
      <LuiButton label="save changes" type="submit" />
    </div>
  </form>
</template>

<script setup lang="ts">
import { LuiButton, LuiField, LuiInput, LuiMessage } from '@luml/lui'
import { useForm } from 'vee-validate'
import { ref, watch } from 'vue'
import { useUserStore } from '@/stores/user'
import { userChangePasswordSchema } from '@/utils/forms/schemas'
import { userChangePasswordInitialValues } from '@/utils/forms/initialValues'
import { getErrorMessage } from '@/helpers/helpers'

const emit = defineEmits<{ success: [] }>()
const userStore = useUserStore()
const passwordInputs = [
  { name: 'current_password', label: 'Old password', autocomplete: 'current-password' },
  { name: 'new_password', label: 'New password', autocomplete: 'new-password' },
  { name: 'confirmPassword', label: 'Confirm password', autocomplete: 'new-password' },
]

const { handleSubmit, values } = useForm({
  initialValues: userChangePasswordInitialValues,
  validationSchema: userChangePasswordSchema,
})
const formResponseError = ref('')

const onFormSubmit = handleSubmit(async ({ current_password, new_password }): Promise<void> => {
  try {
    await userStore.changePassword({ current_password, new_password })
    emit('success')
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
  padding-top: 10px;
}
.inputs {
  display: flex;
  flex-direction: column;
  gap: 20px;
  margin-bottom: 32px;
}

.footer {
  display: flex;
  justify-content: flex-end;
}
</style>
