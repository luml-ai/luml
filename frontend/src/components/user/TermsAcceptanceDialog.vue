<template>
  <slot v-if="state === 'open' && !retrying" />
  <Dialog
    :visible="visible"
    header="Terms of Service"
    modal
    :closable="false"
    :close-on-escape="false"
    :draggable="false"
    :pt="dialogPt"
  >
    <p v-if="state === 'prompt' && termsStore.terms" class="description">
      To continue, please read our
      <a :href="termsStore.terms.terms_url" target="_blank" rel="noopener noreferrer" class="link"
        >Terms of Service</a
      >. By clicking “Accept and continue”, you agree to them. Our
      <a
        :href="termsStore.terms.privacy_policy_url"
        target="_blank"
        rel="noopener noreferrer"
        class="link"
        >Privacy Policy</a
      >
      explains how we handle your data.
    </p>
    <p v-else class="description">
      We could not check whether you have accepted the Terms of Service. Try again, or log out.
    </p>
    <Message v-if="error" severity="error" size="small" variant="simple" class="error">
      {{ error }}
    </Message>
    <template #footer>
      <Button
        label="Log out"
        severity="secondary"
        variant="text"
        :disabled="accepting || retrying"
        @click="logOut"
      />
      <Button
        v-if="state === 'prompt'"
        label="Accept and continue"
        :loading="accepting"
        @click="accept"
      />
      <Button v-else label="Retry" :loading="retrying" @click="retry" />
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import type { DialogPassThroughOptions } from 'primevue'
import { Button, Dialog, Message } from 'primevue'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '@/lib/api'
import { getErrorMessage } from '@/helpers/helpers'
import { useAuthStore } from '@/stores/auth'
import { useTermsStore } from '@/stores/terms'
import { useUserStore } from '@/stores/user'
import { AppLayoutsEnum } from '@/templates/templates.types'

const dialogPt: DialogPassThroughOptions = {
  root: {
    style: 'width: 100%; max-width: 520px',
  },
  header: {
    style: 'text-transform: uppercase; font-size: 20px; padding: 36px 36px 12px;',
  },
  content: {
    style: 'padding: 0 36px;',
  },
  footer: {
    style: 'display: flex; justify-content: flex-end; gap: 8px; padding: 28px 36px 36px;',
  },
}

const authStore = useAuthStore()
const termsStore = useTermsStore()
const userStore = useUserStore()
const route = useRoute()
const router = useRouter()

const accepting = ref(false)
const retrying = ref(false)
const error = ref('')

const termsNeeded = computed(() => {
  if (!authStore.isAuth) return false
  if (userStore.isUserLoaded) return userStore.isTermsAcceptanceRequired
  return route.meta.layout !== AppLayoutsEnum.clear
})

const state = computed<'open' | 'pending' | 'prompt' | 'error'>(() => {
  if (!termsNeeded.value) return 'open'
  if (userStore.isUserLoaded && termsStore.terms) return 'prompt'
  if (termsStore.status === 'idle' || termsStore.status === 'loading') return 'pending'
  if (userStore.isUserLoaded) return 'error'
  if (termsStore.status === 'loaded' && !termsStore.terms) return 'open'
  return userStore.isUserLoadFailed ? 'error' : 'pending'
})

const visible = computed(
  () => state.value === 'prompt' || state.value === 'error' || retrying.value,
)

async function accept() {
  if (!termsStore.terms) return
  accepting.value = true
  error.value = ''
  try {
    await api.acceptTerms(termsStore.terms.version)
    await userStore.loadUser()
  } catch (e) {
    error.value = getErrorMessage(e, 'Unable to save your acceptance. Please try again.')
    await termsStore.reloadTerms()
  } finally {
    accepting.value = false
  }
}

async function logOut() {
  if (route.meta.requireAuth) await router.push({ name: 'home' }).catch(() => {})
  await authStore.logout()
}

async function retry() {
  retrying.value = true
  error.value = ''
  await Promise.allSettled([userStore.loadUser(), termsStore.reloadTerms()])
  retrying.value = false
}

watch(
  termsNeeded,
  (needed) => {
    if (needed) termsStore.loadTerms()
  },
  { immediate: true },
)

watch(visible, (shown) => {
  if (!shown) error.value = ''
})
</script>

<style scoped>
.description {
  color: var(--p-text-muted-color);
  line-height: 1.5;
}

.error {
  margin-top: 12px;
}
</style>
