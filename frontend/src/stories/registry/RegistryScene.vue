<template>
  <OrganizationPreviewShell v-if="ready" :owner="details.members[0]!.user">
    <RouterView />
  </OrganizationPreviewShell>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { useRouter, type RouteRecordRaw } from 'vue-router'
import { spyOn } from 'storybook/test'
import { SIDEBAR_SECTIONS } from '@/constants/constants'
import { api } from '@/lib/api'
import { ModelDownloader } from '@/lib/bucket-service'
import { GitHubService } from '@/lib/github/GitHubService'
import { useAuthStore } from '@/stores/auth'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import OrbitPage from '@/pages/orbits/OrbitPage.vue'
import OrbitRegistryView from '@/pages/orbits/OrbitRegistryView.vue'
import CollectionsView from '@/pages/orbits/CollectionsView.vue'
import TracksView from '@/pages/orbits/TracksView.vue'
import CollectionPage from '@/pages/collection/CollectionPage.vue'
import ArtifactsListView from '@/pages/collection/ArtifactsListView.vue'
import ArtifactPage from '@/pages/collection/artifact/index.vue'
import DashboardView from '@/pages/collection/artifact/DashboardView.vue'
import FilesView from '@/pages/collection/artifact/FilesView.vue'
import TrackPage from '@/pages/orbits/TrackPage.vue'
import { sceneData } from '../organization/fixtures'
import OrganizationPreviewShell from '../organization/OrganizationPreviewShell.vue'
import {
  collections,
  featureReviewDrift,
  featureReviewEntries,
  featureReviewStages,
  featureReviewTrack,
  featureReviewDriftDetails,
  orbitDetails,
  skillMembers,
  teamSkills,
  teamSkillsArtifacts,
  tracks,
} from './fixtures'

export type RegistryPage =
  | 'collections'
  | 'tracks'
  | 'track'
  | 'collection'
  | 'artifact'
  | 'artifact-files'

const ROUTE_NAMES: Record<RegistryPage, string> = {
  collections: 'orbit-collections',
  tracks: 'orbit-tracks',
  track: 'track',
  collection: 'collection',
  artifact: 'artifact',
  'artifact-files': 'artifact-files',
}

const props = defineProps<{ page: RegistryPage }>()
const { organization, details, orbit } = sceneData({})
const router = useRouter()
const orgStore = useOrganizationStore()
const orbitStore = useOrbitsStore()
const ready = ref(false)
const currentOrbit = orbitDetails(orbit)
const encoder = new TextEncoder()

const mocks = [
  spyOn(api.orbitCollections, 'getCollectionsList').mockResolvedValue({
    items: collections,
    cursor: null,
  }),
  spyOn(api.orbitCollections, 'getCollectionsTags').mockResolvedValue(['agents', 'features']),
  spyOn(api.orbitCollections, 'getCollection').mockImplementation(
    async (_, __, id) => collections.find((item) => item.id === id) ?? teamSkills,
  ),
  spyOn(api.orbitTracks, 'listTracks').mockResolvedValue({ items: tracks, cursor: null }),
  spyOn(api.orbitTracks, 'getTrack').mockResolvedValue({
    ...featureReviewTrack,
    stages: featureReviewStages,
  }),
  spyOn(api.orbitTracks, 'listStages').mockResolvedValue(featureReviewStages),
  spyOn(api.orbitTracks, 'listEntries').mockResolvedValue({
    items: featureReviewEntries,
    cursor: null,
  }),
  spyOn(api.artifacts, 'getOrbitArtifacts').mockResolvedValue({
    items: teamSkillsArtifacts,
    cursor: null,
  }),
  spyOn(api.artifacts, 'getById').mockResolvedValue(featureReviewDriftDetails),
  spyOn(api.artifacts, 'getDownloadUrl').mockResolvedValue({ url: 'https://bucket.test/skill' }),
  spyOn(ModelDownloader.prototype, 'getFileFromBucket').mockImplementation(
    async (_, fileName) => encoder.encode(skillMembers[fileName] ?? '').buffer as never,
  ),
  spyOn(api, 'getOrbitDetails').mockResolvedValue(currentOrbit),
  spyOn(api, 'getOrganization').mockResolvedValue(details),
  spyOn(GitHubService, 'getStarsCount').mockResolvedValue(1000),
]

useAuthStore().isAuth = true
orgStore.availableOrganizations = [organization]
orgStore.setCurrentOrganizationId(organization.id)
orgStore.organizationDetails = details
orbitStore.orbitsList = [currentOrbit]
orbitStore.currentOrbitId = orbit.id
orbitStore.setCurrentOrbitDetails(currentOrbit)

const routes: RouteRecordRaw[] = [
  {
    path: '/organization/:organizationId/orbit/:id',
    name: 'orbit',
    component: OrbitPage,
    children: [
      {
        path: '',
        name: 'orbit-registry',
        component: OrbitRegistryView,
        children: [
          { path: '', name: 'orbit-collections', component: CollectionsView },
          { path: 'tracks', name: 'orbit-tracks', component: TracksView },
        ],
      },
    ],
  },
  {
    path: '/organization/:organizationId/orbit/:id/tracks/:trackId',
    name: 'track',
    component: TrackPage,
  },
  {
    path: '/organization/:organizationId/orbit/:id/collection/:collectionId',
    component: CollectionPage,
    children: [
      { path: '', name: 'collection', component: ArtifactsListView },
      {
        path: 'artifacts/:artifactId',
        component: ArtifactPage,
        children: [
          { path: '', name: 'artifact', component: DashboardView },
          { path: 'files', name: 'artifact-files', component: FilesView },
          ...['dataset', 'artifact-card', 'experiment-snapshot', 'attachments', 'lineage'].map(
            (name) => ({ path: name, name, component: { render: () => null } }),
          ),
        ],
      },
    ],
  },
]
for (const route of routes) router.addRoute(route)
const emptyView = { render: () => null }
const placeholderRoutes = [
  ...SIDEBAR_SECTIONS.flatMap((section) => section.items.map((item) => item.route)),
  'compare',
  'organization',
  'setup',
]
for (const name of placeholderRoutes) {
  if (!router.hasRoute(name))
    router.addRoute({ name, path: `/preview/${name}/:organizationId?/:id?`, component: emptyView })
}

const orbitParams = { organizationId: organization.id, id: orbit.id }
const collectionParams = { ...orbitParams, collectionId: teamSkills.id }
const params =
  props.page === 'collections' || props.page === 'tracks'
    ? orbitParams
    : props.page === 'track'
      ? { ...orbitParams, trackId: featureReviewTrack.id }
      : props.page === 'collection'
        ? collectionParams
        : { ...collectionParams, artifactId: featureReviewDrift.id }
void router.replace({ name: ROUTE_NAMES[props.page], params }).then(() => {
  ready.value = true
})

onBeforeUnmount(() => {
  for (const mock of mocks) mock.mockRestore()
})
</script>
