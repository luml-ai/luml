<template>
  <img
    class="agent-avatar"
    :class="{ 'offline-fallback': sprite.muted }"
    :src="sprite.src"
    :alt="alt"
    :width="size"
    :height="size"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { AGENT_COLORS, type AgentCharacter, type AgentColor } from '@/lib/api/agents/interfaces'

type SpriteState = 'idle' | 'offline' | 'working' | 'waiting' | 'done' | 'error'

const props = withDefaults(
  defineProps<{ agent: AgentCharacter; color?: AgentColor; state?: SpriteState; size?: number }>(),
  { color: 'blue', state: 'idle', size: 64 },
)

const sprites = import.meta.glob<string>('./sprites/*.svg', {
  eager: true,
  query: '?url',
  import: 'default',
})

const sprite = computed(() => {
  const { agent, color, state } = props
  const exact = sprites[`./sprites/${agent}-${color}-${state}.svg`]
  if (exact) return { src: exact, muted: false }

  // Offline sprites are grey and only supplied for some character/color pairs.
  if (state === 'offline') {
    for (const otherColor of AGENT_COLORS) {
      const offline = sprites[`./sprites/${agent}-${otherColor}-offline.svg`]
      if (offline) return { src: offline, muted: false }
    }
  }
  return { src: sprites[`./sprites/${agent}-${color}-idle.svg`], muted: state === 'offline' }
})
const alt = computed(() => {
  const name = props.agent.charAt(0).toUpperCase() + props.agent.slice(1)
  return `${name}, ${props.state === 'waiting' ? 'waiting for input' : props.state}`
})
</script>

<style scoped>
.agent-avatar {
  display: block;
  flex: 0 0 auto;
}
.offline-fallback {
  filter: grayscale(1);
}
</style>
