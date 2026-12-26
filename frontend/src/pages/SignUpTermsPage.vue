<template>
  <authorization-wrapper
    title="Create your account"
    :sub-title="subTitle"
    :image="MainImage"
    :hide-sso="true"
  >
    <template #form>
      <form class="form" @submit.prevent="createAccount">
        <terms-checkbox
          v-if="termsStore.terms"
          v-model="accepted"
          :terms="termsStore.terms"
          :invalid="acceptanceMissing"
        />
        <d-button
          type="submit"
          label="Create account"
          rounded
          :loading="creating"
          :disabled="!termsStore.terms"
        />
        <d-button
          type="button"
          label="Cancel"
          severity="secondary"
          variant="text"
          rounded
          :disabled="creating"
          @click="cancel"
        />
        <d-message v-if="error" severity="error" size="small" variant="simple">
          {{ error }}
        </d-message>
      </form>
    </template>
  </authorization-wrapper>
</template>

<script setup lang="ts">
import AuthorizationWrapper from '@/components/authorization/AuthorizationWrapper.vue'
import TermsCheckbox from '@/components/authorization/TermsCheckbox.vue'
import MainImage from '@/assets/img/form-bg.webp'

import { computed, onBeforeMount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useTermsStore } from '@/stores/terms'
import { getErrorMessage } from '@/helpers/helpers'
import { clearStoredAuthRedirect, getStoredAuthRedirect } from '@/utils/authRedirect'
import { clearPendingOAuthSignUp, getPendingOAuthSignUp } from '@/utils/pendingOAuthSignUp'

const authStore = useAuthStore()
const termsStore = useTermsStore()
const router = useRouter()

const pending = getPendingOAuthSignUp()
const accepted = ref(false)
const acceptanceMissing = ref(false)
const creating = ref(false)
const error = ref('')

const subTitle = computed(() =>
  pending
    ? `There is no LUML account for ${pending.email} yet. Accept the Terms of Service to create it.`
    : undefined,
)

function takeStoredRedirect() {
  const redirect = getStoredAuthRedirect()
  clearStoredAuthRedirect()
  return redirect
}

async function createAccount() {
  if (!pending || !termsStore.terms || creating.value) return
  acceptanceMissing.value = !accepted.value
  if (acceptanceMissing.value) return

  const acceptedVersion = termsStore.terms.version
  creating.value = true
  error.value = ''
  try {
    await authStore.completeOAuthSignUp(pending.provider, pending.signup_token, acceptedVersion)
    clearPendingOAuthSignUp()
    router.push(takeStoredRedirect() || { name: 'home' })
  } catch (e) {
    error.value = getErrorMessage(e, 'Unable to create your account. Please try again.')
    await termsStore.reloadTerms()
    if (termsStore.terms?.version !== acceptedVersion) accepted.value = false
  } finally {
    creating.value = false
  }
}

function cancel() {
  clearPendingOAuthSignUp()
  const redirect = takeStoredRedirect()
  router.push({ name: 'sign-in', query: redirect ? { redirect } : {} })
}

watch(accepted, () => {
  acceptanceMissing.value = false
})

watch(
  () => termsStore.terms?.version,
  () => {
    accepted.value = false
  },
)

onBeforeMount(async () => {
  if (!pending) {
    router.replace({ name: 'sign-in' })
    return
  }
  await termsStore.loadTerms()
  if (!termsStore.terms) {
    error.value = 'Unable to load the Terms of Service. Reload the page to try again.'
  }
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
</style>
