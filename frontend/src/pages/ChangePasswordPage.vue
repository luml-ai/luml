<template>
  <authorization-wrapper title="Reset password" :image="MainImage" :hide-sso="true">
    <template #form>
      <form class="form" novalidate @submit="onFormSubmit">
        <LuiMessage v-if="!token" severity="error" size="small" variant="simple"
          >Invalid or missing reset link</LuiMessage
        >
        <AuthorizationField name="password" label="New password" type="password" />
        <AuthorizationField name="password_confirm" label="Confirm password" type="password" />
        <LuiButton type="submit" label="Save" rounded />
      </form>
    </template>
    <template #footer>
      <router-link :to="{ name: 'sign-in' }" class="link">Back to Sign in</router-link>
    </template>
  </authorization-wrapper>
</template>

<script setup lang="ts">
import { LuiButton, LuiMessage, useToast } from '@luml/lui'
import { useForm } from 'vee-validate'
import AuthorizationField from '@/components/authorization/AuthorizationField.vue'
import { onBeforeMount, ref } from 'vue'
import AuthorizationWrapper from '@/components/authorization/AuthorizationWrapper.vue'

import MainImage from '@/assets/img/form-bg.webp'
import { useRouter } from 'vue-router'

import { useUserStore } from '@/stores/user'

import { resetPasswordInitialValues } from '@/utils/forms/initialValues'
import { resetPasswordSchema } from '@/utils/forms/schemas'
import { passwordResetSuccessToast, simpleErrorToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'

const userStore = useUserStore()
const toast = useToast()
const router = useRouter()

const { handleSubmit } = useForm({
  initialValues: resetPasswordInitialValues,
  validationSchema: resetPasswordSchema,
})
const token = ref<string | null>(null)

const onFormSubmit = handleSubmit(async ({ password }): Promise<void> => {
  if (!token.value) return

  try {
    await userStore.resetPassword(token.value, password)

    toast.add(passwordResetSuccessToast)
    router.push({ name: 'sign-in' })
  } catch (error) {
    toast.add(
      simpleErrorToast(getErrorMessage(error, 'Unable to reset password. Please try again.')),
    )
  }
})

onBeforeMount(() => {
  const urlParams = new URLSearchParams(window.location.search)
  const urlToken = urlParams.get('token')
  if (urlToken) token.value = urlToken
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
