<script setup lang="ts">
import { AvatarRoot, AvatarImage, AvatarFallback } from 'reka-ui'
defineProps<{
  label?: string
  image?: string
  size?: 'large' | 'xlarge'
  shape?: 'circle' | 'square'
}>()
</script>

<template>
  <AvatarRoot class="lui-avatar" :class="[size, shape]">
    <AvatarImage v-if="image" :src="image" :alt="label ?? ''" />
    <AvatarFallback
      ><slot>{{ label }}</slot></AvatarFallback
    >
  </AvatarRoot>
</template>

<style scoped>
.lui-avatar {
  display: inline-grid;
  place-items: center;
  overflow: hidden;
  vertical-align: middle;
  width: var(--p-avatar-width);
  height: var(--p-avatar-height);
  font-size: var(--p-avatar-font-size);
  background: var(--p-avatar-background);
  color: var(--p-avatar-color);
  border-radius: var(--p-avatar-border-radius);
}
.large {
  width: var(--p-avatar-lg-width);
  height: var(--p-avatar-lg-height);
  font-size: var(--p-avatar-lg-font-size);
}
.xlarge {
  width: var(--p-avatar-xl-width);
  height: var(--p-avatar-xl-height);
  font-size: var(--p-avatar-xl-font-size);
}
.circle {
  border-radius: 50%;
}
img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
</style>
