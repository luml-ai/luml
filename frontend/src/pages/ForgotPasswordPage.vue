<template>
  <authorization-wrapper
    title="Forgot password?"
    sub-title="Enter your email to receive a new password"
    :image="MainImage"
    :hide-sso="true"
  >
    <template #form>
      <form class="form" novalidate @submit="onFormSubmit">
        <AuthorizationField name="email" label="Email" type="email" />
        <LuiButton type="submit" label="Send email" rounded />
      </form>
    </template>
    <template #footer>
      <router-link :to="{ name: 'sign-in' }" class="link">Back to Sign in</router-link>
    </template>
  </authorization-wrapper>
</template>

<script setup lang="ts">
import { LuiButton, useToast } from '@luml/lui'
import { useForm } from 'vee-validate'
import AuthorizationField from '@/components/authorization/AuthorizationField.vue'
import AuthorizationWrapper from '@/components/authorization/AuthorizationWrapper.vue'

import MainImage from '@/assets/img/form-bg.webp'

import { useAuthStore } from '@/stores/auth'

import { forgotPasswordInitialValues } from '@/utils/forms/initialValues'
import { forgotPasswordSchema } from '@/utils/forms/schemas'
import { emailSentVerifyToast, simpleErrorToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'

const toast = useToast()
const authStore = useAuthStore()

const { handleSubmit } = useForm({
  initialValues: forgotPasswordInitialValues,
  validationSchema: forgotPasswordSchema,
})
const onFormSubmit = handleSubmit(async ({ email }): Promise<void> => {
  try {
    await authStore.forgotPassword(email)
    toast.add(emailSentVerifyToast)
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'An unknown error has occurred')))
  }
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 25px;
}

.form > .auth-field {
  gap: 5px;
}
</style>
