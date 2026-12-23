import type { AxiosInstance } from 'axios'
import { deleteSkillFiles } from '../organization-skills/delete-files'
import type {
  AgentCharacter,
  AgentColor,
  AgentLevelValue,
  AgentOrbit,
  OrganizationAgent,
  AgentMemory,
  BackupSchedule,
} from './interfaces'

export interface CreateAgentPayload {
  name: string
  character: AgentCharacter
  color: AgentColor
  bucket_secret_id: string
  level: AgentLevelValue
  orbit_id?: string
  user_id?: string
}

export type UpdateAgentPayload = Partial<
  Omit<CreateAgentPayload, 'bucket_secret_id' | 'level' | 'orbit_id' | 'user_id'>
> & {
  role?: string
}

export interface AgentPairingResponse {
  agent: OrganizationAgent
  pairing_key: string
}

export class AgentsApi {
  constructor(private api: AxiosInstance) {}

  async list(organizationId: string): Promise<OrganizationAgent[]> {
    const { data } = await this.api.get<OrganizationAgent[]>(
      `/v1/organizations/${organizationId}/agents`,
    )
    return data
  }

  async get(organizationId: string, agentId: string): Promise<OrganizationAgent> {
    const { data } = await this.api.get<OrganizationAgent>(
      `/v1/organizations/${organizationId}/agents/${agentId}`,
    )
    return data
  }

  async listOrbits(organizationId: string, agentId: string): Promise<AgentOrbit[]> {
    const { data } = await this.api.get<AgentOrbit[]>(
      `/v1/organizations/${organizationId}/agents/${agentId}/orbits`,
    )
    return data
  }

  async addToOrbit(organizationId: string, agentId: string, orbitId: string): Promise<void> {
    await this.api.put(`/v1/organizations/${organizationId}/orbits/${orbitId}/agents/${agentId}`)
  }

  async removeFromOrbit(organizationId: string, agentId: string, orbitId: string): Promise<void> {
    await this.api.delete(`/v1/organizations/${organizationId}/orbits/${orbitId}/agents/${agentId}`)
  }

  async getMemory(organizationId: string, agentId: string): Promise<AgentMemory> {
    const { data } = await this.api.get<AgentMemory>(
      `/v1/organizations/${organizationId}/agents/${agentId}/memory`,
    )
    return data
  }

  async setBackup(
    organizationId: string,
    agentId: string,
    schedule: BackupSchedule | null,
  ): Promise<void> {
    await this.api.put(`/v1/organizations/${organizationId}/agents/${agentId}/memory`, { schedule })
  }

  async retryBackup(organizationId: string, agentId: string): Promise<void> {
    await this.api.post(`/v1/organizations/${organizationId}/agents/${agentId}/memory/backup`)
  }

  async restoreCheckpoint(
    organizationId: string,
    agentId: string,
    checkpointId: string,
    confirmedHarness: string | null,
  ): Promise<void> {
    await this.api.post(
      `/v1/organizations/${organizationId}/agents/${agentId}/memory/${checkpointId}/restore`,
      { confirmed_harness: confirmedHarness },
    )
  }

  async getRole(organizationId: string, agentId: string): Promise<string> {
    const { data } = await this.api.get<string>(
      `/v1/organizations/${organizationId}/agents/${agentId}/role`,
    )
    return data
  }

  async create(organizationId: string, payload: CreateAgentPayload): Promise<AgentPairingResponse> {
    const { data } = await this.api.post<AgentPairingResponse>(
      `/v1/organizations/${organizationId}/agents`,
      payload,
    )
    return data
  }

  async regenerateKey(organizationId: string, agentId: string): Promise<AgentPairingResponse> {
    const { data } = await this.api.post<AgentPairingResponse>(
      `/v1/organizations/${organizationId}/agents/${agentId}/regenerate-key`,
    )
    return data
  }

  async update(
    organizationId: string,
    agentId: string,
    payload: UpdateAgentPayload,
  ): Promise<OrganizationAgent> {
    const { data } = await this.api.patch<OrganizationAgent>(
      `/v1/organizations/${organizationId}/agents/${agentId}`,
      payload,
    )
    return data
  }

  async rePair(organizationId: string, agentId: string): Promise<AgentPairingResponse> {
    const { data } = await this.api.post<AgentPairingResponse>(
      `/v1/organizations/${organizationId}/agents/${agentId}/re-pair`,
    )
    return data
  }

  async updateClient(
    organizationId: string,
    agentId: string,
    version: string,
  ): Promise<OrganizationAgent> {
    const { data } = await this.api.post<OrganizationAgent>(
      `/v1/organizations/${organizationId}/agents/${agentId}/update-client`,
      { version },
    )
    return data
  }

  async retire(organizationId: string, agentId: string): Promise<OrganizationAgent> {
    const { data } = await this.api.post<OrganizationAgent>(
      `/v1/organizations/${organizationId}/agents/${agentId}/retire`,
    )
    return data
  }

  async delete(organizationId: string, agentId: string): Promise<void> {
    await deleteSkillFiles(this.api, `/v1/organizations/${organizationId}/agents/${agentId}`)
  }
}
