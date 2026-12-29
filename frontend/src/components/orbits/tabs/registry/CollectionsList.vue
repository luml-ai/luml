<template>
  <LuiVirtualList
    :items="list"
    :itemSize="160"
    lazy
    @lazy-load="$emit('lazy-load', $event)"
    class="collections"
    style="height: calc(100vh - 300px); margin-bottom: -70px"
  >
    <template v-slot:item="{ item }">
      <div class="card-wrapper">
        <CollectionCard
          :key="item.id"
          :edit-available="editAvailable"
          :data="item"
        ></CollectionCard>
      </div>
    </template>
  </LuiVirtualList>
</template>

<script setup lang="ts">
import type { OrbitCollection } from '@/lib/api/orbit-collections/interfaces'
import { LuiVirtualList, type VirtualListRange } from '@luml/lui'
import { computed } from 'vue'
import { useOrbitsStore } from '@/stores/orbits'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import CollectionCard from './CollectionCard.vue'

type Props = {
  list: OrbitCollection[]
}

type Emits = {
  (e: 'lazy-load', event: VirtualListRange): void
}

defineProps<Props>()
defineEmits<Emits>()

const orbitsStore = useOrbitsStore()

const editAvailable = computed(() => {
  return !!orbitsStore.getCurrentOrbitPermissions?.collection.includes(PermissionEnum.update)
})
</script>

<style scoped>
.collections {
  contain: strict;
  transform: translateZ(0);
  will-change: scroll-position;
}

.card-wrapper {
  will-change: transform;
}
</style>
