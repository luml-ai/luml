<template>
  <div class="wrapper">
    <div class="body">
      <div class="content">
        <div class="headings">
          <h1 class="main-title">{{ title }}</h1>
          <h3 v-if="subTitle" class="sub-title">{{ subTitle }}</h3>
        </div>
        <div class="form-wrapper">
          <slot name="form"></slot>
        </div>
        <template v-if="services && !hideSso">
          <span class="line">or</span>
          <div class="services">
            <d-button
              v-for="service in services"
              :key="service.id"
              variant="outlined"
              class="button-plain"
              link
              @click="() => service.action()"
            >
              <span class="service-label">{{ service.label }}</span>
              <img :src="service.icon" alt="" width="24" height="24" class="icon" />
            </d-button>
            <d-message v-if="servicesError" severity="error" size="small" variant="simple">
              {{ servicesError }}
            </d-message>
          </div>
        </template>

        <p v-if="termsNotice" class="terms">
          By {{ termsAction }}, you agree to our
          <a :href="termsNotice.terms_url" target="_blank" rel="noopener noreferrer" class="link"
            >Terms of Service</a
          >. Our
          <a
            :href="termsNotice.privacy_policy_url"
            target="_blank"
            rel="noopener noreferrer"
            class="link"
            >Privacy Policy</a
          >
          explains how we handle your data.
        </p>

        <div class="footer">
          <slot name="footer"></slot>
        </div>
      </div>
    </div>
    <div class="image">
      <img :src="image" alt="LUML" class="img" />
    </div>
  </div>
</template>

<script setup lang="ts">
import type { IAuthorizationService, TAuthorizationWrapperProps } from './interfaces'
import GoogleIcon from '@/assets/img/authorization-services/google.svg'
import MicrosoftIcon from '@/assets/img/authorization-services/microsoft.svg'
// import GitHubIcon from '@/assets/img/authorization-services/github.svg'
import { useAuthStore } from '@/stores/auth'
import { useUserStore } from '@/stores/user'
import { useTermsStore } from '@/stores/terms'
import { computed, onBeforeMount, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getErrorMessage } from '@/helpers/helpers'
import {
  clearStoredAuthRedirect,
  getStoredAuthRedirect,
  storeAuthRedirect,
} from '@/utils/authRedirect'
import { storeShownTermsVersion, takeShownTermsVersion } from '@/utils/shownTerms'

const authStore = useAuthStore()
const userStore = useUserStore()
const termsStore = useTermsStore()
const router = useRouter()
const route = useRoute()

const props = defineProps<TAuthorizationWrapperProps>()

const servicesError = ref('')
const termsNotice = computed(() => (props.hideSso ? null : termsStore.terms))
const termsAction = computed(() =>
  props.signUpLabel
    ? `clicking “${props.signUpLabel}” or continuing with Google or Microsoft`
    : 'continuing with Google or Microsoft',
)

function startSsoLogin(provider: 'google' | 'microsoft') {
  storeAuthRedirect(route.query.redirect)
  storeShownTermsVersion(termsNotice.value?.version)
  window.location.href = `${import.meta.env.VITE_API_URL}/v1/auth/${provider}/login`
}

const services: IAuthorizationService[] = [
  {
    id: 'google',
    label: 'Continue with Google',
    icon: GoogleIcon,
    action: () => startSsoLogin('google'),
  },
  {
    id: 'microsoft',
    label: 'Continue with Microsoft',
    icon: MicrosoftIcon,
    action: () => startSsoLogin('microsoft'),
  },
  // {
  //   id: 'github',
  //   label: 'Sign in with Github',
  //   icon: GitHubIcon,
  //   action: () => console.log('Github'),
  // },
]

onBeforeMount(async () => {
  termsStore.loadTerms()
  const urlParams = new URLSearchParams(window.location.search)
  const code = urlParams.get('code')
  const state = urlParams.get('state')
  const provider = state?.split('.')[0]
  if (!code || !state) return
  try {
    if (provider === 'google') {
      await authStore.loginWithGoogle(code, state, takeShownTermsVersion())
    } else if (provider === 'microsoft') {
      await authStore.loginWithMicrosoft(code, state, takeShownTermsVersion())
    } else {
      return
    }
    await userStore.loadUser()
    const redirect = getStoredAuthRedirect()
    clearStoredAuthRedirect()
    router.push(redirect || { name: 'home' })
  } catch (e) {
    servicesError.value = getErrorMessage(e, 'Unable to sign in. Please try again.')
  }
})
</script>

<style scoped>
.wrapper {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  background-color: var(--p-card-background);
  border-radius: 16px;
  width: 100%;
  max-width: 990px;
  margin: 0 auto;
  overflow: hidden;
  box-shadow: var(--card-shadow);
}

.body {
  padding: 28px 48px;
  align-self: center;
  display: flex;
  flex-direction: column;
  justify-content: center;
}

.form-wrapper {
  margin-bottom: 20px;
}

.headings {
  margin-bottom: 24px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.main-title {
  font-weight: 600;
  font-size: 28px;
}

.sub-title {
  color: var(--p-text-muted-color);
  font-size: 16px;
}

.form-wrapper {
  margin-bottom: 24px;
}

.line {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  gap: 10px;
  align-items: center;
  line-height: 1;
  margin-bottom: 24px;
  color: var(--p-text-muted-color);

  &::before,
  &::after {
    content: '';
    height: 1px;
    background-color: var(--p-divider-border-color);
  }
}

.services {
  display: flex;
  flex-direction: column;
  gap: 20px;
  margin-bottom: 24px;
}

.button-plain {
  border-color: var(--p-inputtext-border-color);
  color: var(--p-button-text-plain-color);
}

.button-plain:not(:disabled):hover {
  background-color: var(--p-button-outlined-plain-hover-background);
  border-color: var(--p-inputtext-border-color);
  color: var(--p-button-text-plain-color);
}

.button-plain:not(:disabled):active {
  background-color: var(--p-button-outlined-plain-active-background);
  border-color: var(--p-inputtext-border-color);
  color: var(--p-button-text-plain-color);
}

.service-label {
  font-weight: 500;
}

.icon {
  width: 24px;
  height: 24px;
  object-fit: contain;
}

.terms {
  margin-bottom: 24px;
  text-align: center;
  line-height: 1.5;
  color: var(--p-text-muted-color);
}

.footer {
  text-align: center;
  color: var(--p-text-muted-color);
}

.image {
  position: relative;
}

.img {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

@media (max-width: 992px) {
  .wrapper {
    max-width: 527px;
    display: block;
  }
}

@media (min-width: 768px) {
  .body {
    min-height: 640px;
  }
}

@media (max-width: 768px) {
  .body {
    padding: 30px;
  }
}
</style>
