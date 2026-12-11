const STORAGE_KEY = 'shown-terms-version'

export function storeShownTermsVersion(version: string | undefined) {
  if (version) sessionStorage.setItem(STORAGE_KEY, version)
  else sessionStorage.removeItem(STORAGE_KEY)
}

export function takeShownTermsVersion() {
  const version = sessionStorage.getItem(STORAGE_KEY) ?? undefined
  sessionStorage.removeItem(STORAGE_KEY)
  return version
}
