<template>
  <LuiField
    v-for="(name, index) in names"
    :key="name"
    :name="'inputs[' + index + ']'"
    :label="cutStringOnMiddle(name, 24)"
    floating
    v-slot="{ field }"
  >
    <LuiInput v-bind="field" fluid />
  </LuiField>
</template>

<script setup lang="ts">
import { LuiField, LuiInput } from '@luml/lui'
import { cutStringOnMiddle } from '@/helpers/helpers'

defineProps<{ names: string[] }>()
</script>
