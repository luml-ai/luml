import { ArtifactStatusEnum } from '@/lib/api/artifacts/interfaces'
import type { ListedAgent, OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import type {
  Skill,
  SkillAgent,
  SkillVersion,
  SkillVersionChoice,
} from '@/lib/api/organization-skills/interfaces'

/** What an agent gets of a skill: a stage it follows or a version it is pinned to. */
export type ChoiceKey = `stage:${string}` | `version:${string}`

export interface VersionOption {
  key: ChoiceKey
  kind: 'stage' | 'version'
  label: string
  /** The version a followed stage is on now, or the pinned version. */
  version: number
}

export interface VersionGroup {
  label: string
  items: VersionOption[]
}

export const DEFAULT_STAGE = 'Production'

/** Uploaded versions, newest first: only these can be followed or pinned. */
export function uploadedVersions(versions: SkillVersion[]): SkillVersion[] {
  return versions
    .filter((version) => version.artifact.status === ArtifactStatusEnum.uploaded)
    .sort((a, b) => b.version - a.version)
}

function stageVersion(versions: SkillVersion[], stageId: string): SkillVersion | undefined {
  return uploadedVersions(versions).find((version) => version.stage_id === stageId)
}

export function versionGroups(versions: SkillVersion[], stages: TrackStage[]): VersionGroup[] {
  const follow: VersionOption[] = stages.flatMap((stage) => {
    const version = stageVersion(versions, stage.id)
    return version
      ? [{ key: `stage:${stage.id}`, kind: 'stage', label: stage.name, version: version.version }]
      : []
  })
  const pin: VersionOption[] = uploadedVersions(versions).map((version) => ({
    key: `version:${version.id}`,
    kind: 'version',
    label: `v${version.version}`,
    version: version.version,
  }))
  return [
    { label: 'Follow a stage', items: follow },
    { label: 'Pin a version', items: pin },
  ].filter((group) => group.items.length)
}

/** A new agent follows Production when a version has it, else it is pinned to the latest. */
export function defaultChoice(versions: SkillVersion[], stages: TrackStage[]): ChoiceKey | null {
  const production = stages.find((stage) => stage.name === DEFAULT_STAGE)
  if (production && stageVersion(versions, production.id)) return `stage:${production.id}`
  const latest = uploadedVersions(versions)[0]
  return latest ? `version:${latest.id}` : null
}

export function agentChoice(agent: Pick<SkillAgent, 'stage_id' | 'version_id'>): ChoiceKey | null {
  if (agent.stage_id) return `stage:${agent.stage_id}`
  return agent.version_id ? `version:${agent.version_id}` : null
}

export function choicePayload(key: ChoiceKey): SkillVersionChoice {
  const [kind, id] = splitKey(key)
  return kind === 'stage' ? { stage_id: id } : { version_id: id }
}

function splitKey(key: ChoiceKey): ['stage' | 'version', string] {
  const index = key.indexOf(':')
  return [key.slice(0, index) as 'stage' | 'version', key.slice(index + 1)]
}

/** How a choice reads: a followed stage with the version it is on now, or a pinned version. */
export function describeChoice(
  key: ChoiceKey,
  versions: SkillVersion[],
  stages: TrackStage[],
): { follows: string | null; version: number | null } {
  const [kind, id] = splitKey(key)
  if (kind === 'stage') {
    return {
      follows: stages.find((stage) => stage.id === id)?.name ?? null,
      version: stageVersion(versions, id)?.version ?? null,
    }
  }
  return { follows: null, version: versions.find((version) => version.id === id)?.version ?? null }
}

/** Agents pinned to a version: while they are, it cannot be deleted. Followers never block. */
export function pinnedAgents(version: SkillVersion): SkillAgent[] {
  return version.used_by.filter((agent) => !agent.stage_id)
}

/** Names in a sentence: "Orbie", "Orbie and Codie", "Orbie, Codie and Pixel". */
export function listNames(names: string[]): string {
  return names.length < 2
    ? (names[0] ?? '')
    : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`
}

/** An agent with a skill as agent lists show it, with its status and harness when known. */
export function listedAgent(agent: SkillAgent, agents: OrganizationAgent[]): ListedAgent {
  const known = agents.find((item) => item.id === agent.agent_id)
  return {
    id: agent.agent_id,
    name: agent.name,
    character: agent.character,
    color: agent.color,
    status: known?.status ?? 'offline',
    harness: known?.harness ?? null,
  }
}

/** Agents that can be given a skill: active and declared `skills` when they paired. */
export function takesSkills(agent: OrganizationAgent): boolean {
  return (
    (agent.status === 'online' || agent.status === 'offline') &&
    agent.capabilities.skills?.version === 1
  )
}

export interface ConfirmText {
  header: string
  message: string
}

export function deleteVersionsText(versions: SkillVersion[], skillName: string): ConfirmText {
  const names = [...versions].sort((a, b) => b.version - a.version).map((v) => `v${v.version}`)
  return {
    header: `Delete ${listNames(names)}?`,
    message: `Their files are deleted. No agent uses ${names.length === 1 ? 'it' : 'them'}, and the other versions of ${skillName} stay.`,
  }
}

/** Versions that agents are pinned to cannot be deleted until the agents move. */
export function versionsInUseText(
  versions: SkillVersion[],
  settingsTitle = 'Skill settings',
): ConfirmText | null {
  const inUse = [...versions]
    .sort((a, b) => b.version - a.version)
    .filter((v) => pinnedAgents(v).length)
  if (!inUse.length) return null
  const names = listNames(inUse.map((version) => `v${version.version}`))
  const agents = [...new Set(inUse.flatMap((version) => pinnedAgents(version).map((a) => a.name)))]
  return {
    header: `${names} ${inUse.length === 1 ? 'is' : 'are'} in use`,
    message: `${listNames(agents)} ${agents.length === 1 ? 'uses' : 'use'} ${inUse.length === 1 ? 'it' : 'them'}. Move them to another version in ${settingsTitle} first, then delete ${names}.`,
  }
}

export function deleteSkillText(skill: Pick<Skill, 'name' | 'agents'>): ConfirmText {
  const agents = skill.agents.map((agent) => agent.name)
  return {
    header: `Delete ${skill.name}?`,
    message: agents.length
      ? `It is deleted with all its versions, from the organization and from the agents it is assigned to: ${listNames(agents)}.`
      : 'It is deleted with all its versions.',
  }
}
