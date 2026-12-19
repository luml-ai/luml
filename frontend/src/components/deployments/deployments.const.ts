import type { CreateDeploymentForm } from './deployments.interfaces'

export const getInitialFormData = (
  collectionId?: string,
  modelId?: string,
): CreateDeploymentForm => {
  return {
    name: '',
    description: '',
    tags: [],
    collectionId: collectionId ?? '',
    modelId: modelId ?? '',
    satelliteId: '',
    monitoringEnabled: false,
    secretDynamicAttributes: [],
    dynamicAttributes: [],
    secretEnvs: [],
    notSecretEnvs: [],
    customVariables: [],
    satelliteFields: [],
  }
}
