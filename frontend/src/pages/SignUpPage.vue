<template>
  <authorization-wrapper title="Sign up" sub-title="Welcome to LUML" :image="MainImage">
    <template #form>
      <form class="form" novalidate @submit="onFormSubmit">
        <AuthorizationField name="username" label="Name" clearable />
        <AuthorizationField name="email" label="Email" clearable />
        <AuthorizationField name="password" label="Password" type="password" />
        <LuiButton type="submit" label="Sign up" rounded />
        <LuiMessage v-if="formResponseError" severity="error" size="small" variant="simple">
          {{ formResponseError }}
        </LuiMessage>
      </form>
    </template>
    <template #footer>
      <span>Already have an account? </span>
      <router-link :to="signInRoute" class="link">Sign in</router-link>
    </template>
  </authorization-wrapper>
</template>

<script setup lang="ts">
import { LuiButton, LuiMessage } from '@luml/lui'
import { useForm } from 'vee-validate'
import AuthorizationField from '@/components/authorization/AuthorizationField.vue'
import AuthorizationWrapper from '@/components/authorization/AuthorizationWrapper.vue'
import MainImage from '@/assets/img/form-bg.webp'

import { computed, ref, watch } from 'vue'

import { useAuthStore } from '@/stores/auth'
import { useRoute, useRouter } from 'vue-router'
import { signUpInitialValues } from '@/utils/forms/initialValues'
import { signUpSchema } from '@/utils/forms/schemas'
import { getErrorMessage } from '@/helpers/helpers'
import { getSafeAuthRedirect, storeAuthRedirect } from '@/utils/authRedirect'

const authStore = useAuthStore()
const router = useRouter()
const route = useRoute()

const { handleSubmit, values } = useForm({
  initialValues: signUpInitialValues,
  validationSchema: signUpSchema,
})
const formResponseError = ref('')
const redirect = computed(() => getSafeAuthRedirect(route.query.redirect))
const signInRoute = computed(() => ({
  name: 'sign-in',
  query: redirect.value ? { redirect: redirect.value } : {},
}))

const onFormSubmit = handleSubmit(async ({ username, email, password }): Promise<void> => {
  try {
    await authStore.signUp({ email, password, full_name: username })
    storeAuthRedirect(redirect.value)
    router.push({
      name: 'email-check',
      query: redirect.value ? { redirect: redirect.value } : {},
    })
  } catch (e: unknown) {
    formResponseError.value = getErrorMessage(e, 'Form is invalid')
  }
})
watch(values, () => {
  formResponseError.value = ''
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
</style>
