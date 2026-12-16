import type { AxiosInstance } from 'axios'
import qs from 'qs'
import { deleteSkillFiles } from './delete-files'
import type {
  AgentSkill,
  AgentSkillIn,
  Skill,
  SkillArtifactIn,
  SkillCreated,
  SkillUpdateIn,
  SkillVersion,
  SkillVersionChoice,
  SkillVersionCreated,
  SkillScope,
  SkillVersionUpdateIn,
} from './interfaces'

export class OrganizationSkillsApi {
  constructor(private api: AxiosInstance) {}

  private path(organizationId: string, rest = ''): string {
    return `/v1/organizations/${organizationId}/skills${rest}`
  }

  private scoped({ organizationId, agentId }: SkillScope, rest = ''): string {
    if (!agentId) return this.path(organizationId, rest)
    return `/v1/organizations/${organizationId}/agents/${agentId}/own-skills${rest}`
  }

  async setBucket(organizationId: string, bucketSecretId: string): Promise<void> {
    await this.api.put(this.path(organizationId, '/bucket'), { bucket_secret_id: bucketSecretId })
  }

  async list(organizationId: string): Promise<Skill[]> {
    const { data } = await this.api.get<Skill[]>(this.path(organizationId))
    return data
  }

  async create(scope: SkillScope, artifact: SkillArtifactIn): Promise<SkillCreated> {
    const { data } = await this.api.post<SkillCreated>(this.scoped(scope), artifact)
    return data
  }

  async get(scope: SkillScope, skillId: string): Promise<Skill> {
    const { data } = await this.api.get<Skill>(this.scoped(scope, `/${skillId}`))
    return data
  }

  async update(organizationId: string, skillId: string, payload: SkillUpdateIn): Promise<Skill> {
    const { data } = await this.api.patch<Skill>(this.path(organizationId, `/${skillId}`), payload)
    return data
  }

  async delete(scope: SkillScope, skillId: string): Promise<void> {
    await deleteSkillFiles(this.api, this.scoped(scope, `/${skillId}`))
  }

  async listVersions(scope: SkillScope, skillId: string): Promise<SkillVersion[]> {
    const { data } = await this.api.get<SkillVersion[]>(this.scoped(scope, `/${skillId}/versions`))
    return data
  }

  async createVersion(
    scope: SkillScope,
    skillId: string,
    artifact: SkillArtifactIn,
  ): Promise<SkillVersionCreated> {
    const { data } = await this.api.post<SkillVersionCreated>(
      this.scoped(scope, `/${skillId}/versions`),
      artifact,
    )
    return data
  }

  async getVersion(scope: SkillScope, skillId: string, versionId: string): Promise<SkillVersion> {
    const { data } = await this.api.get<SkillVersion>(
      this.scoped(scope, `/${skillId}/versions/${versionId}`),
    )
    return data
  }

  async updateVersion(
    scope: SkillScope,
    skillId: string,
    versionId: string,
    payload: SkillVersionUpdateIn,
  ): Promise<SkillVersion> {
    const { data } = await this.api.patch<SkillVersion>(
      this.scoped(scope, `/${skillId}/versions/${versionId}`),
      payload,
    )
    return data
  }

  async deleteVersions(scope: SkillScope, skillId: string, versionIds: string[]): Promise<void> {
    await deleteSkillFiles(this.api, this.scoped(scope, `/${skillId}/versions`), {
      params: { version_ids: versionIds },
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
    })
  }

  async getVersionDownloadUrl(
    scope: SkillScope,
    skillId: string,
    versionId: string,
  ): Promise<{ url: string }> {
    const { data } = await this.api.get<{ url: string }>(
      this.scoped(scope, `/${skillId}/versions/${versionId}/download-url`),
    )
    return data
  }

  private agentPath(organizationId: string, agentId: string, rest = ''): string {
    return `/v1/organizations/${organizationId}/agents/${agentId}/skills${rest}`
  }

  async listAgentSkills(organizationId: string, agentId: string): Promise<AgentSkill[]> {
    const { data } = await this.api.get<AgentSkill[]>(this.agentPath(organizationId, agentId))
    return data
  }

  async giveAgentSkills(
    organizationId: string,
    agentId: string,
    skills: AgentSkillIn[],
  ): Promise<AgentSkill[]> {
    const { data } = await this.api.post<AgentSkill[]>(this.agentPath(organizationId, agentId), {
      skills,
    })
    return data
  }

  async changeAgentSkill(
    organizationId: string,
    agentId: string,
    skillId: string,
    choice: SkillVersionChoice,
  ): Promise<AgentSkill> {
    const { data } = await this.api.patch<AgentSkill>(
      this.agentPath(organizationId, agentId, `/${skillId}`),
      choice,
    )
    return data
  }

  async takeAgentSkill(organizationId: string, agentId: string, skillId: string): Promise<void> {
    await this.api.delete(this.agentPath(organizationId, agentId, `/${skillId}`))
  }

  async listOwnSkills(organizationId: string, agentId: string): Promise<AgentSkill[]> {
    const { data } = await this.api.get<AgentSkill[]>(this.scoped({ organizationId, agentId }))
    return data
  }

  async changeOwnSkill(
    organizationId: string,
    agentId: string,
    skillId: string,
    choice: SkillVersionChoice,
  ): Promise<AgentSkill> {
    const { data } = await this.api.patch<AgentSkill>(
      this.scoped({ organizationId, agentId }, `/${skillId}`),
      choice,
    )
    return data
  }
}
