<template>
  <div v-if="tags.length" class="tags">
    <LuiTag v-for="(tag, index) in visibleTags" :key="index" class="tag" :title="tag">
      <span class="tag-label">{{ tag }}</span>
    </LuiTag>
    <span v-if="visibleTags.length < tags.length" class="more-tags">
      +{{ tags.length - visibleTags.length }}
    </span>
  </div>
  <span v-else>-</span>
</template>

<script setup lang="ts">
import { LuiTag } from '@luml/lui'
import { computed } from 'vue'

const CELL_WIDTH = 203
const MORE_TAGS_WIDTH = 30
const AVAILABLE_WIDTH = CELL_WIDTH - MORE_TAGS_WIDTH
const TAG_PADDING = 8
const GAP = 4
const LETTER_WIDTH = 10

type Props = {
  tags: string[]
}

const props = defineProps<Props>()

const visibleTags = computed(() => {
  const { tags } = props.tags.reduce(
    (acc, tag) => {
      const tagWidth = tag.length * LETTER_WIDTH + TAG_PADDING * 2
      if (acc.tags.length && acc.width + tagWidth > AVAILABLE_WIDTH) {
        return acc
      }
      acc.width += tagWidth + GAP
      acc.tags.push(tag)
      return acc
    },
    { tags: [] as string[], width: 0 },
  )
  return tags
})
</script>

<style scoped>
.tags {
  display: flex;
  align-items: center;
  gap: 4px;
  width: 203px;
  overflow: hidden;
}

.tag {
  font-weight: 400;
  flex-shrink: 1;
  min-width: 0;
  max-width: 100%;
}

.tag-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.more-tags {
  color: var(--p-tag-primary-color);
  font-size: 12px;
  flex-shrink: 0;
}
</style>
