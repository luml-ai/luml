<template>
  <div class="panel">
    <div v-if="$slots.title" class="title"><slot name="title" /></div>
    <div><slot name="content" /></div>
    <div v-if="$slots.footer"><slot name="footer" /></div>
  </div>
</template>

<style scoped>
.panel {
  display: flex;
  flex-direction: column;
  gap: var(--p-card-body-gap);
  padding: var(--p-card-body-padding);
  border: 1px solid var(--p-content-border-color);
  border-radius: var(--p-card-border-radius);
  background: var(--p-card-background);
  box-shadow: var(--p-card-shadow);
  color: var(--p-card-color);
}

.title {
  font-weight: var(--p-card-title-font-weight);
}
</style>
