<template>
  <authorization-wrapper title="Sign in" sub-title="Welcome to LUML" :image="MainImage">
    <template #form>
      <form class="form" novalidate @submit="onFormSubmit">
        <AuthorizationField name="email" label="Email" clearable />
        <AuthorizationField name="password" label="Password" type="password" />
        <LuiButton type="submit" label="Sign in" rounded />
        <LuiMessage v-if="formResponseError" severity="error" size="small" variant="simple">
          {{ formResponseError }}
        </LuiMessage>
      </form>
    </template>
    <template #footer>
      <div class="footer-message">
        <span>Don`t have an account? </span>
        <router-link :to="signUpRoute" class="link">Sign up</router-link>
      </div>
      <router-link :to="{ name: 'forgot-password' }" class="link">Forgot password?</router-link>
    </template>
  </authorization-wrapper>
</template>

<script setup lang="ts">
import { LuiButton, LuiMessage } from '@luml/lui'
import { useForm } from 'vee-validate'
import AuthorizationField from '@/components/authorization/AuthorizationField.vue'

import { computed, ref, watch } from 'vue'

import AuthorizationWrapper from '@/components/authorization/AuthorizationWrapper.vue'
import MainImage from '@/assets/img/form-bg.webp'

import { signInInitialValues } from '@/utils/forms/initialValues'
import { signInSchema } from '@/utils/forms/schemas'

import { useAuthStore } from '@/stores/auth'
import { useRoute, useRouter } from 'vue-router'
import { getErrorMessage } from '@/helpers/helpers'
import { clearStoredAuthRedirect, getSafeAuthRedirect } from '@/utils/authRedirect'

const authStore = useAuthStore()
const router = useRouter()
const route = useRoute()

const { handleSubmit, values } = useForm({
  initialValues: signInInitialValues,
  validationSchema: signInSchema,
})
const formResponseError = ref('')
const redirect = computed(() => getSafeAuthRedirect(route.query.redirect))
const signUpRoute = computed(() => ({
  name: 'sign-up',
  query: redirect.value ? { redirect: redirect.value } : {},
}))

const onFormSubmit = handleSubmit(async (data): Promise<void> => {
  try {
    await authStore.signIn(data)
    clearStoredAuthRedirect()
    router.push(redirect.value || { name: 'home' })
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
  gap: 20px;
}

.footer-message {
  margin-bottom: 16px;
}
</style>
