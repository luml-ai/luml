<template>
  <authorization-wrapper
    title="Check your email"
    sub-title="Thank you for signing up! You should see a verification link in your email (it might be in your spam folder)."
    :image="MainImage"
    :hide-sso="true"
  >
    <template #form>
      <LuiButton type="submit" label="Use another account" rounded fluid @click="goToSignUp" />
    </template>
    <!--<template #footer>
      <span>Did not receive it?</span>
      <router-link :to="{ name: 'sign-in' }" class="link"> Resend link</router-link>
    </template>-->
  </authorization-wrapper>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import AuthorizationWrapper from '@/components/authorization/AuthorizationWrapper.vue'

import MainImage from '@/assets/img/form-bg.webp'
import { getSafeAuthRedirect } from '@/utils/authRedirect'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()

function goToSignUp() {
  const redirect = getSafeAuthRedirect(route.query.redirect)
  router.push({ name: 'sign-up', query: redirect ? { redirect } : {} })
}
</script>
