<template>
  <LuiMessage v-if="success" severity="success">{{ success }}</LuiMessage>
  <form v-else class="form" novalidate @submit="onSubmit">
    <LuiField
      v-slot="{ field }"
      name="new_email"
      label="New email"
      floating
      :validate-on-value-update="false"
    >
      <LuiInput v-bind="field" type="email" autocomplete="email" fluid />
    </LuiField>
    <LuiField
      v-slot="{ field }"
      name="current_password"
      label="Current password"
      floating
      :validate-on-value-update="false"
    >
      <LuiInput v-bind="field" type="password" autocomplete="current-password" toggle-mask fluid />
    </LuiField>
    <LuiMessage v-if="error" severity="error" variant="simple">{{ error }}</LuiMessage>
    <LuiButton type="submit" label="Send confirmation link" :loading="pending" />
  </form>
</template>

<script setup lang="ts">
import { LuiButton, LuiField, LuiInput, LuiMessage } from '@luml/lui'
import { useForm } from 'vee-validate'
import { ref } from 'vue'
import { api } from '@/lib/api'
import { userChangeEmailSchema } from '@/utils/forms/schemas'
import { getErrorMessage } from '@/helpers/helpers'

const { handleSubmit } = useForm({
  initialValues: { new_email: '', current_password: '' },
  validationSchema: userChangeEmailSchema,
})
const success = ref('')
const error = ref('')
const pending = ref(false)

const onSubmit = handleSubmit(async (values): Promise<void> => {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try {
    const response = await api.changeEmail(values)
    success.value = response.detail
  } catch (cause) {
    error.value = getErrorMessage(cause, 'Unable to request email change. Please try again.')
  } finally {
    pending.value = false
  }
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding-top: 10px;
}
</style>
