<template>
  <div
    ref="label"
    role="tooltip"
    class="bubble"
    :class="{ flipped }"
    :style="{
      '--bubble': bubble.color,
      left: (flipped ? bubble.left - 8 : bubble.right + 8) + 'px',
      top: bubble.top + 'px',
    }"
  >
    <svg viewBox="0 0 7 12" aria-hidden="true">
      <path d="M0.5,6 L7,1 L7,11 Z" />
    </svg>
    <slot />
  </div>
</template>

<script setup lang="ts">
import { ref, watchPostEffect } from 'vue'

const props = defineProps<{
  bubble: { color: string; left: number; right: number; top: number }
}>()
const label = ref<HTMLElement>()
const flipped = ref(false)

watchPostEffect(() => {
  const { right } = props.bubble
  const node = label.value
  if (node?.parentElement)
    flipped.value = right + 8 + node.offsetWidth > node.parentElement.clientWidth
})
</script>

<style scoped>
.bubble {
  position: absolute;
  pointer-events: none;
  transform: translateY(-50%);
  padding: 4px 8px;
  border-radius: 6px;
  border: 1px solid white;
  background: var(--bubble);
  color: white;
  font:
    12px/1.4 Inter,
    sans-serif;
  width: max-content;
  max-width: 100%;
  overflow-wrap: anywhere;
}
.bubble :slotted(b) {
  font-weight: 600;
}
.bubble svg {
  position: absolute;
  left: -7px;
  top: 50%;
  width: 7px;
  height: 12px;
  transform: translateY(-50%);
  overflow: visible;
  fill: var(--bubble);
  stroke: white;
}
.bubble.flipped {
  transform: translate(-100%, -50%);
}
.bubble.flipped svg {
  left: auto;
  right: -7px;
  transform: translateY(-50%) scaleX(-1);
}
</style>
