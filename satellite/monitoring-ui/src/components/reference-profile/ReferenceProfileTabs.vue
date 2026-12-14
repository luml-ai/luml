<template>
  <LuiTabs
    :items="REFERENCE_PROFILE_VIEWS"
    :model-value="view"
    @update:model-value="view = $event as ReferenceProfileView"
  />
</template>

<script setup lang="ts">
import { LuiTabs } from '@luml/lui'
import { REFERENCE_PROFILE_VIEWS } from '@/constants/reference-profile'
import type { ReferenceProfileView } from '@/types/reference-profile'

const view = defineModel<ReferenceProfileView>({ required: true })
</script>
