<template>
  <Dialog
    :visible="visible"
    header="Terms of Service"
    modal
    :closable="false"
    :close-on-escape="false"
    :draggable="false"
    :pt="dialogPt"
  >
    <p v-if="termsStore.terms" class="description">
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
    <Message v-if="error" severity="error" size="small" variant="simple" class="error">
      {{ error }}
    </Message>
    <template #footer>
      <Button
        label="Log out"
        severity="secondary"
        variant="text"
        :disabled="accepting"
        @click="authStore.logout()"
      />
      <Button label="Accept and continue" :loading="accepting" @click="accept" />
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import type { DialogPassThroughOptions } from 'primevue'
import { Button, Dialog, Message } from 'primevue'
import { computed, ref, watch } from 'vue'
import { api } from '@/lib/api'
import { getErrorMessage } from '@/helpers/helpers'
import { useAuthStore } from '@/stores/auth'
import { useTermsStore } from '@/stores/terms'
import { useUserStore } from '@/stores/user'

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

const accepting = ref(false)
const error = ref('')

const visible = computed(() => userStore.isTermsAcceptanceRequired && !!termsStore.terms)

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

watch(
  () => userStore.isTermsAcceptanceRequired,
  (required) => {
    if (required) termsStore.loadTerms()
  },
  { immediate: true },
)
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
