import type { ApiMocks } from './api-mocks'
import {
  ORG_ID,
  ORBIT_ID,
  USER_FIXTURE,
  makeOrganization,
  makeOrganizationDetails,
  makeMember,
  makeOrbit,
  makeOrbitDetails,
  makeBucketSecret,
  makeCollection,
  makeCollectionsListResponse,
} from './data'

export async function mockCollectionsBaseline(apiMocks: ApiMocks): Promise<void> {
  await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
  await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
  await apiMocks.get('**/v1/users/me/invitations', [])
  await apiMocks.get(new RegExp(`/v1/organizations/${ORG_ID}/orbits(\\?|$)`), [makeOrbit()])
  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}(\\?|$)`),
    makeOrganizationDetails({ members: [makeMember()] }),
  )
  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}(\\?|$)`),
    makeOrbitDetails(),
  )
  await apiMocks.get(`**/v1/organizations/${ORG_ID}/bucket-secrets`, [makeBucketSecret()])

  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/collections`),
    makeCollectionsListResponse([makeCollection()]),
  )
}

export const orbitRegistryUrl = `/organization/${ORG_ID}/orbit/${ORBIT_ID}`
