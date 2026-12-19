import { z } from 'zod'
import { emptyToUndefined } from './helpers'

export const experimentSchema = z.object({
  name: z.string().min(3).max(255),
  description: emptyToUndefined(z.string().min(3).max(255)),
  tags: emptyToUndefined(z.array(z.string().min(3).max(255))),
})
