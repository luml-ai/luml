<template>
  <div class="terms">
    <div class="acceptance">
      <d-checkbox
        v-model="accepted"
        input-id="terms-acceptance"
        binary
        :invalid="invalid"
        :pt="{ input: { 'aria-required': 'true' } }"
      />
      <label for="terms-acceptance">
        I accept the
        <a :href="terms.terms_url" target="_blank" rel="noopener noreferrer" class="link"
          >Terms of Service</a
        >
      </label>
    </div>
    <d-message v-if="invalid" severity="error" size="small" variant="simple">
      Accept the Terms of Service to continue.
    </d-message>
    <p class="privacy">
      Our
      <a :href="terms.privacy_policy_url" target="_blank" rel="noopener noreferrer" class="link"
        >Privacy Policy</a
      >
      explains how we handle your data.
    </p>
  </div>
</template>

<script setup lang="ts">
import type { ITerms } from '@/lib/api/api.interfaces'

defineProps<{ terms: ITerms; invalid?: boolean }>()

const accepted = defineModel<boolean>({ required: true })
</script>

<style scoped>
.terms {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.acceptance {
  display: flex;
  align-items: center;
  gap: 8px;
}

.privacy {
  font-size: 14px;
  line-height: 1.5;
  color: var(--p-text-muted-color);
}
</style>
