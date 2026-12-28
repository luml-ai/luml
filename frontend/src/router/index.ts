import { createRouter, createWebHistory } from 'vue-router'
import { AppLayoutsEnum } from '@/templates/templates.types'
import { installMiddlewares } from './middlewares'

import HomePage from '@/pages/HomePage.vue'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      name: 'home',
      component: HomePage,
    },
    {
      path: '/express-tasks',
      meta: { sidebarRoute: 'express-tasks' },
      children: [
        {
          path: '',
          name: 'express-tasks',
          component: () => import('../pages/ExpressTasksPage.vue'),
        },
        {
          path: 'classification',
          name: 'classification',
          component: () => import('../pages/ClassificationPage.vue'),
          meta: {
            showInvalidMessage: 992,
          },
        },
        {
          path: 'regression',
          name: 'regression',
          component: () => import('../pages/RegressionPage.vue'),
          meta: {
            showInvalidMessage: 992,
          },
        },
        {
          path: 'forecasting',
          name: 'forecasting',
          component: () => import('../pages/ForecastingPage.vue'),
          meta: {
            showInvalidMessage: 992,
          },
        },
        {
          path: 'runtime',
          name: 'runtime',
          component: () => import('../pages/RuntimePage.vue'),
          meta: {
            showInvalidMessage: 992,
          },
        },
        {
          path: 'prompt-fusion/:mode?',
          name: 'prompt-fusion',
          component: () => import('../pages/PromptFusionPage.vue'),
          meta: {
            mobileAvailable: false,
            showInvalidMessage: 992,
          },
        },
        {
          path: 'notebooks',
          name: 'notebooks',
          component: () => import('../pages/NotebooksPage.vue'),
        },
      ],
    },
    {
      path: '/sign-up',
      name: 'sign-up',
      component: () => import('../pages/SignUpPage.vue'),
      meta: {
        layout: AppLayoutsEnum.clear,
      },
    },
    {
      path: '/sign-up/terms',
      name: 'sign-up-terms',
      component: () => import('../pages/SignUpTermsPage.vue'),
      meta: {
        layout: AppLayoutsEnum.clear,
      },
    },
    {
      path: '/sign-in',
      name: 'sign-in',
      component: () => import('../pages/SignInPage.vue'),
      meta: {
        layout: AppLayoutsEnum.clear,
      },
    },
    {
      path: '/forgot-password',
      name: 'forgot-password',
      component: () => import('../pages/ForgotPasswordPage.vue'),
      meta: {
        layout: AppLayoutsEnum.clear,
      },
    },
    {
      path: '/change-password',
      name: 'change-password',
      component: () => import('../pages/ChangePasswordPage.vue'),
      meta: {
        layout: AppLayoutsEnum.clear,
      },
    },
    {
      path: '/email-changed',
      name: 'email-changed',
      component: () => import('../pages/EmailChangedPage.vue'),
      meta: { layout: AppLayoutsEnum.clear },
    },
    {
      path: '/email-check',
      name: 'email-check',
      component: () => import('../pages/EmailCheckPage.vue'),
      meta: {
        layout: AppLayoutsEnum.clear,
      },
    },
    {
      path: '/email-confirmed',
      name: 'email-confirmed',
      component: () => import('../pages/EmailConfirmedPage.vue'),
      meta: {
        layout: AppLayoutsEnum.clear,
      },
    },
    {
      path: '/classification',
      redirect: (to) => ({
        name: 'classification',
        query: to.query,
        hash: to.hash,
      }),
    },
    {
      path: '/regression',
      redirect: (to) => ({
        name: 'regression',
        query: to.query,
        hash: to.hash,
      }),
    },
    {
      path: '/forecasting',
      redirect: (to) => ({
        name: 'forecasting',
        query: to.query,
        hash: to.hash,
      }),
    },
    {
      path: '/runtime',
      redirect: (to) => ({
        name: 'runtime',
        query: to.query,
        hash: to.hash,
      }),
    },
    {
      path: '/prompt-fusion/:mode?',
      redirect: (to) => ({
        name: 'prompt-fusion',
        params: to.params,
        query: to.query,
        hash: to.hash,
      }),
    },
    {
      path: '/notebooks',
      redirect: (to) => ({
        name: 'notebooks',
        query: to.query,
        hash: to.hash,
      }),
    },
    {
      path: '/setup',
      name: 'setup',
      component: () => import('../pages/orbits/SetupPage.vue'),
    },
    {
      path: '/organization/:organizationId/orbits',
      name: 'orbits',
      component: () => import('../pages/orbits/index.vue'),
      meta: { requireAuth: true },
    },
    {
      path: '/organization/:organizationId/orbit/:id',
      name: 'orbit',
      component: () => import('../pages/orbits/OrbitPage.vue'),
      meta: { requireAuth: true, orbitMiddleware: true },
      children: [
        {
          path: '',
          name: 'orbit-registry',
          component: () => import('../pages/orbits/OrbitRegistryView.vue'),
          children: [
            {
              path: '',
              name: 'orbit-collections',
              component: () => import('../pages/orbits/CollectionsView.vue'),
            },
            {
              path: 'tracks',
              name: 'orbit-tracks',
              component: () => import('../pages/orbits/TracksView.vue'),
            },
          ],
        },
        {
          path: 'deployments',
          name: 'orbit-deployments',
          component: () => import('../pages/orbits/OrbitDeploymentsView.vue'),
        },
        {
          path: 'satellites',
          name: 'orbit-satellites',
          component: () => import('../pages/orbits/OrbitSatellitesView.vue'),
        },
        {
          path: 'secrets',
          name: 'orbit-secrets',
          component: () => import('../pages/orbits/OrbitDeploymentsView.vue'),
        },
        {
          path: 'flow',
          name: 'orbit-flow',
          component: () => import('../pages/orbits/OrbitFlowView.vue'),
        },
      ],
    },
    {
      path: '/organization/:organizationId/orbit/:id/tracks/:trackId',
      name: 'track',
      component: () => import('../pages/orbits/TrackPage.vue'),
      meta: {
        requireAuth: true,
        orbitMiddleware: true,
      },
    },
    {
      path: '/organization/:organizationId/orbit/:id/collection/:collectionId',
      component: () => import('../pages/collection/CollectionPage.vue'),
      meta: {
        requireAuth: true,
        orbitMiddleware: true,
      },
      children: [
        {
          path: '',
          name: 'collection',
          component: () => import('../pages/collection/ArtifactsListView.vue'),
        },
        {
          path: 'artifacts/:artifactId',
          component: () => import('../pages/collection/artifact/index.vue'),
          children: [
            {
              path: '',
              name: 'artifact',
              component: () => import('../pages/collection/artifact/DashboardView.vue'),
            },
            {
              path: 'data',
              name: 'dataset',
              component: () => import('../pages/collection/artifact/DatasetView.vue'),
            },
            {
              path: 'card',
              name: 'artifact-card',
              component: () => import('../pages/collection/artifact/CardView.vue'),
            },
            {
              path: 'experiment-snapshot',
              name: 'experiment-snapshot',
              component: () => import('../pages/collection/artifact/SnapshotView.vue'),
            },
            {
              path: 'attachments',
              name: 'attachments',
              component: () => import('../pages/collection/artifact/AttachmentsView.vue'),
            },
            {
              path: 'files',
              name: 'artifact-files',
              component: () => import('../pages/collection/artifact/FilesView.vue'),
            },
            {
              path: 'lineage',
              name: 'lineage',
              component: () => import('../pages/collection/artifact/LineageView.vue'),
            },
          ],
        },
        {
          path: 'compare',
          name: 'compare',
          component: () => import('../pages/collection/compare/CompareView.vue'),
        },
      ],
    },
    {
      path: '/organization/:organizationId/orbit/:id/deployments/:deploymentId/schema',
      name: 'deployment-schema',
      component: () => import('../pages/DeploymentSchemaPage.vue'),
      meta: {
        requireAuth: true,
        orbitMiddleware: true,
      },
    },
    {
      path: '/organization/:organizationId/orbit/:id/deployments/:deploymentId/monitoring',
      name: 'deployment-monitoring',
      component: () => import('../pages/DeploymentMonitoringPage.vue'),
      meta: {
        requireAuth: true,
        orbitMiddleware: true,
      },
    },
    {
      path: '/organization/:organizationId/agent/:agentId',
      name: 'agent-profile',
      component: () => import('../pages/organization/AgentProfilePage.vue'),
      props: true,
      meta: { requireAuth: true },
    },
    {
      path: '/organization/:id',
      name: 'organization',
      component: () => import('../pages/organization/index.vue'),
      meta: {
        requireAuth: true,
      },
      children: [
        {
          path: '',
          name: 'organization-members',
          component: () => import('../components/organizations/OrganizationMembers.vue'),
        },
        {
          path: 'orbits-list',
          name: 'organization-orbits',
          component: () => import('../components/organizations/OrganizationOrbits.vue'),
        },
        {
          path: 'buckets',
          name: 'organization-buckets',
          component: () => import('../components/organizations/registry/OrganizationRegistry.vue'),
        },
        {
          path: 'relays',
          name: 'organization-relays',
          component: () => import('../components/organizations/relays/OrganizationRelays.vue'),
        },
        {
          path: 'skills',
          name: 'organization-skills',
          component: () => import('../components/organizations/OrganizationSkills.vue'),
        },
        {
          path: 'secrets',
          name: 'organization-secrets',
          component: () => import('../components/organizations/OrganizationSecrets.vue'),
        },
      ],
    },
    {
      path: '/organization/:organizationId/skills/:skillId',
      name: 'organization-skill',
      component: () => import('../pages/organization/SkillPage.vue'),
      props: true,
      meta: { requireAuth: true, sidebarRoute: 'organization' },
    },
    {
      path: '/organization/:organizationId/skills/:skillId/versions/:versionId',
      component: () => import('../pages/organization/SkillVersionPage.vue'),
      props: true,
      meta: { requireAuth: true, sidebarRoute: 'organization' },
      children: [
        {
          path: '',
          name: 'organization-skill-version',
          component: () => import('../pages/organization/SkillVersionOverview.vue'),
        },
        {
          path: 'files',
          name: 'organization-skill-version-files',
          component: () => import('../pages/organization/SkillVersionFiles.vue'),
        },
      ],
    },
    {
      path: '/organization/:organizationId/agent/:agentId/skills/:skillId',
      name: 'agent-own-skill',
      component: () => import('../pages/organization/SkillPage.vue'),
      props: true,
      meta: { requireAuth: true, sidebarRoute: 'organization' },
    },
    {
      path: '/organization/:organizationId/agent/:agentId/skills/:skillId/versions/:versionId',
      component: () => import('../pages/organization/SkillVersionPage.vue'),
      props: true,
      meta: { requireAuth: true, sidebarRoute: 'organization' },
      children: [
        {
          path: '',
          name: 'agent-own-skill-version',
          component: () => import('../pages/organization/SkillVersionOverview.vue'),
        },
        {
          path: 'files',
          name: 'agent-own-skill-version-files',
          component: () => import('../pages/organization/SkillVersionFiles.vue'),
        },
      ],
    },
    {
      path: '/invitations',
      name: 'invitations',
      component: HomePage,
      meta: {
        requireAuth: true,
      },
    },
    {
      path: '/api-key',
      name: 'api-key',
      component: HomePage,
      meta: {
        requireAuth: true,
      },
    },
    {
      path: '/:pathMatch(.*)*',
      name: '404',
      component: () => import('../pages/404Page.vue'),
    },
  ],
})

installMiddlewares(router)

export default router
