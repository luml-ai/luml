<template>
  <LuiConfirmDialog group="delete" class="max-w-md!">
    <p class="my-2 text-sm text-muted-color">Please type "delete" to confirm</p>
    <LuiInput v-model="input" placeholder="delete" fluid size="small" @vue:unmounted="input = ''" />
    <template #footer="{ message, reject, accept }">
      <LuiButton :label="message.rejectProps?.label ?? 'cancel'" @click="reject" />
      <LuiButton
        variant="outlined"
        severity="warn"
        :label="message.acceptProps?.label ?? 'delete'"
        :disabled="input !== 'delete'"
        @click="accept"
      />
    </template>
  </LuiConfirmDialog>
</template>

<script setup lang="ts">
import { LuiButton, LuiConfirmDialog, LuiInput } from '@luml/lui'
import { ref } from 'vue'

const input = ref('')
</script>
