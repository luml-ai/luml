<template>
  <div class="navigation">
    <LuiButton severity="secondary" @click="$router.back()">Back</LuiButton>
    <LuiButton :disabled="!isNextStepAvailable" @click="$emit('continue')">
      <span>Continue</span>
      <arrow-right :size="14" />
    </LuiButton>
  </div>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import { ArrowRight } from '@lucide/vue'

type Props = {
  isNextStepAvailable: boolean
}
type Emits = {
  continue: []
}

defineProps<Props>()
defineEmits<Emits>()
</script>

<style scoped>
.navigation {
  display: flex;
  justify-content: flex-end;
  width: 100%;
  gap: 24px;
  background-color: var(--p-content-background);
  position: fixed;
  bottom: 0;
  left: 0;
  padding: 5px 100px 44px 0;
}
</style>
