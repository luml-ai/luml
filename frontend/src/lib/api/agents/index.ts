import type { AxiosInstance } from 'axios'
import type { AgentCharacter, AgentColor, OrganizationAgent } from './interfaces'

export interface CreateAgentPayload {
  name: string
  character: AgentCharacter
  color: AgentColor
  bucket_secret_id: string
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
}
