<template>
  <p class="mb-2 flex items-center gap-1.5 text-sm text-muted-color">
    <Flag :size="14" />
    Re-run of
    <RouterLink
      v-if="rerun.group_id"
      class="text-primary hover:underline"
      :to="{
        name: ROUTE_NAMES.EXPERIMENT_METRICS,
        params: { groupId: rerun.group_id, experimentId: rerun.id },
      }"
      >{{ rerun.name }}</RouterLink
    >
    <span v-else v-tooltip.top="'This experiment is not in this tracker'">{{
      rerun.name || rerun.id
    }}</span>
    from its checkpoint at step {{ rerun.step.toLocaleString('en-US') }}
  </p>
</template>

<script setup lang="ts">
import { Flag } from '@lucide/vue'
import type { Rerun } from '@luml/experiments'
import { ROUTE_NAMES } from '@/router/router.const'

defineProps<{ rerun: Rerun }>()
</script>
