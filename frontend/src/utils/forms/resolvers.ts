import { z } from 'zod'
import { zodResolver } from '@primevue/forms/resolvers/zod'
import { tagsSchema } from './schemas'
import { combineValidators, getSatelliteValidator } from '@/helpers/helpers'
import type { CreateDeploymentForm } from '@/components/deployments/deployments.interfaces'
import type { Ref } from 'vue'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'

type Resolver = ReturnType<typeof zodResolver>

export const collectionCreatorResolver: Resolver = zodResolver(
  z.object({
    description: z.string().max(1000),
    name: z.string().min(1).max(100),
    type: z.string().min(1),
    tags: tagsSchema.optional(),
  }),
)

export const trackCreatorResolver: Resolver = zodResolver(
  z.object({
    name: z.string().min(1),
    artifact_type: z.string().min(1),
  }),
)

export const collectionEditorResolver: Resolver = zodResolver(
  z.object({
    name: z.string().min(1).max(100),
    description: z.string().max(1000).optional(),
    bucket_secret_id: z.string(),
  }),
)

export const artifactCreateResolver: Resolver = zodResolver(
  z.object({
    name: z.string().min(1),
    description: z.string(),
    type: z.nativeEnum(ArtifactTypeEnum),
    file: z.instanceof(FileList).refine((file) => file?.length == 1, 'File is required.'),
    tags: z.array(z.string()),
  }),
)

export const artifactEditResolver: Resolver = zodResolver(
  z.object({
    name: z.string().min(1),
    description: z.string(),
    tags: z.array(z.string()),
  }),
)

export const modelUploadResolver: Resolver = zodResolver(
  z.object({
    orbit: z.string(),
    collection: z.string(),
    name: z.string().min(1),
    description: z.string(),
    tags: z.array(z.string()),
  }),
)

export const satellitesResolver: Resolver = zodResolver(
  z.object({
    name: z.string().min(1).max(100),
    description: z.string().max(1000).optional(),
  }),
)

const keyValueSchema = z.object({
  key: z.string().min(1, 'Key is required'),
  value: z.string().min(1, 'Value is required'),
})

const valueSchema = z.object({
  value: z.union([
    z.string().nullable().optional(),
    z.number().nullable().optional(),
    z.boolean().nullable().optional(),
  ]),
})

export const deploymentEditorResolver: Resolver = zodResolver(
  z.object({
    name: z.string().trim().min(1).max(100),
    description: z.string().max(1000).nullable().optional(),
    tags: tagsSchema.optional().default([]),
    monitoringEnabled: z.boolean().optional(),
    secretDynamicAttributes: z.array(valueSchema).optional(),
  }),
)

export const createDeploymentResolver = (formData: Ref<CreateDeploymentForm>): Resolver =>
  zodResolver(
    z.object({
      name: z.string().trim().min(1).max(100),
      description: z.string().max(1000).optional(),
      tags: tagsSchema.optional().default([]),
      collectionId: z.string().min(1),
      modelId: z.string().min(1),
      satelliteId: z.string().min(1),
      secretDynamicAttributes: z.array(valueSchema).optional(),
      secretEnvs: z.array(valueSchema).optional(),
      notSecretEnvs: z.array(valueSchema).optional(),
      customVariables: z.array(keyValueSchema).optional(),
      satelliteFields: z.array(z.any()).superRefine((fields, ctx) => {
        formData.value.satelliteFields.forEach((field, index) => {
          const validator = combineValidators(
            field.validators.map(getSatelliteValidator),
            field.required,
          )
          const result = validator.safeParse(fields[index]?.value)
          if (!result.success) {
            result.error.issues.forEach((issue) => {
              ctx.addIssue({
                ...issue,
                path: [index, 'value'],
              })
            })
          }
        })
      }),
    }),
  )
