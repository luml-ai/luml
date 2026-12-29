import type { InputHTMLAttributes } from 'vue'

export function inputAttrs(attrs: Record<string, unknown>, invalid?: boolean): InputHTMLAttributes {
  const input = { ...attrs }
  delete input.class
  delete input.style
  if (invalid) input['aria-invalid'] = true
  return input
}

export function validateAfterBlur({ touched }: { touched: boolean }): {
  validateOnModelUpdate: boolean
  validateOnChange: boolean
} {
  return { validateOnModelUpdate: touched, validateOnChange: false }
}
