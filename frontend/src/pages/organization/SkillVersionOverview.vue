<template>
  <div class="card">
    <ArtifactDetails :artifact="version.artifact" with-manifest :in-registry="false" />
  </div>
</template>

<script setup lang="ts">
import ArtifactDetails from '@/components/orbits/tabs/registry/collection/artifact/ArtifactDetails.vue'
import type { SkillVersion } from '@/lib/api/organization-skills/interfaces'

defineProps<{ version: SkillVersion }>()
</script>

<style scoped>
.card {
  padding: 20px;
  background-color: var(--p-card-background);
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  box-shadow: var(--card-shadow);
}
</style>
