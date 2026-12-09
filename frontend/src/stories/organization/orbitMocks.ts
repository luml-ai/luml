import { spyOn } from 'storybook/test'
import { api } from '@/lib/api'
import { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import type { OrganizationDetails, OrbitMember } from '@/lib/api/api.interfaces'
import type { AgentOrbit, OrganizationAgent } from '@/lib/api/agents/interfaces'

export function orbitStoryMocks(
  organization: OrganizationDetails,
  agents: OrganizationAgent[],
  memberships: Map<string, AgentOrbit[]>,
) {
  function person(orbitId: string, userId: string, role: OrbitRoleEnum): OrbitMember {
    const member = organization.members.find((member) => member.user.id === userId)!
    return { ...member, orbit_id: orbitId, role }
  }
  const people = new Map(
    organization.orbits.map((orbit) => [
      orbit.id,
      organization.members
        .filter((_, i) => i === 0 || i === 2)
        .map((member) => person(orbit.id, member.user.id, OrbitRoleEnum.member)),
    ]),
  )
  return [
    spyOn(api.relays, 'getRelays').mockResolvedValue([]),
    spyOn(api, 'getOrbitDetails').mockImplementation(async (_, id) => {
      const orbit = organization.orbits.find((orbit) => orbit.id === id)!
      const members = people.get(id) ?? []
      const roster = agents.filter((agent) =>
        memberships.get(agent.id)?.some((item) => item.id === id),
      )
      return {
        ...orbit,
        members,
        agents: [...roster],
        total_members: members.length + roster.length,
      }
    }),
    spyOn(api, 'createOrbit').mockImplementation(async (_, payload) => {
      const id = 'orbit-' + (organization.orbits.length + 1)
      const members = payload.members.map((member) => person(id, member.user_id, member.role))
      people.set(id, members)
      for (const agentId of payload.agent_ids ?? []) {
        memberships.set(agentId, [
          ...(memberships.get(agentId) ?? []),
          {
            id,
            name: payload.name,
            added_at: '2026-11-12T12:00:00Z',
          },
        ])
      }
      return {
        ...organization.orbits[0]!,
        ...payload,
        id,
        total_members: members.length + (payload.agent_ids?.length ?? 0),
      }
    }),
    spyOn(api, 'addMemberToOrbit').mockImplementation(async (_, payload) => {
      const member = person(payload.orbit_id, payload.user_id, payload.role)
      people.get(payload.orbit_id)!.push(member)
      return member
    }),
    spyOn(api, 'updateOrbitMember').mockImplementation(async (_, orbitId, payload) => {
      const member = people.get(orbitId)!.find((item) => item.id === payload.id)!
      member.role = payload.role
      return member
    }),
    spyOn(api, 'deleteOrbitMember').mockImplementation(async (_, orbitId, id) => {
      people.set(
        orbitId,
        people.get(orbitId)!.filter((item) => item.id !== id),
      )
      return { detail: 'Member removed' }
    }),
  ]
}
