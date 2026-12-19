<template>
  <footer id="footer" class="footer">
    <p>© LUML 2025</p>
  </footer>
</template>

<script setup lang="ts"></script>

<style scoped>
.footer {
  padding: 8px;
  padding-right: calc(var(--scrollbar-width, 0px) + 8px);
  background-color: var(--p-content-background);
  border-top: 1px solid var(--p-divider-border-color);
  text-align: center;
  color: var(--p-text-muted-color);
  font-size: 10px;
  font-weight: 300;
  line-height: 1.2;
}
</style>
