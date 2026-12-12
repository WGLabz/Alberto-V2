<script setup lang="ts">
import { ref } from 'vue';
import { useRouter } from 'vue-router';
import { AlertCircle, Moon, Shield, Sun } from 'lucide-vue-next';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore, type SessionInfo } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

const router = useRouter();
const auth = useAuthStore();
const ui = useUiStore();
const { request } = useApi();

const username = ref('');
const password = ref('');
const loading = ref(false);
const error = ref<string | null>(null);

async function submit() {
  error.value = null;
  loading.value = true;
  try {
    const data = await request<{
      access_token: string;
      refresh_token: string;
      session: SessionInfo;
    }>('/api/v1/auth/login', {
      method: 'POST',
      skipAuth: true,
      body: JSON.stringify({
        username: username.value,
        password: password.value,
        device_name: 'Alberto Web Console',
        platform: 'web',
      }),
    });
    auth.setTokens(data);
    await router.push({ name: 'village' });
  } catch (err) {
    error.value = (err as Error).message || 'Invalid credentials';
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="login-page">
    <div class="corner-toggle">
      <BaseButton variant="ghost" size="sm" aria-label="Toggle theme" @click="ui.toggleTheme()">
        <Sun v-if="ui.theme === 'dark'" :size="16" />
        <Moon v-else :size="16" />
      </BaseButton>
    </div>

    <BaseCard padding="lg" class="login-card">
      <form class="stack" @submit.prevent="submit">
        <div class="login-brand">
          <div class="brand-mark" aria-hidden="true">
            <Shield :size="18" />
          </div>
          <div>
            <h1 class="login-title editorial-title">Alberto v2</h1>
            <p class="muted">Household Personal AI Butler</p>
          </div>
        </div>

        <BaseInput
          v-model="username"
          label="Username"
          placeholder="owner"
          autocomplete="username"
        />
        <BaseInput
          v-model="password"
          label="Password"
          type="password"
          placeholder="••••••••"
          autocomplete="current-password"
        />

        <div v-if="error" class="login-error" role="alert">
          <AlertCircle :size="14" class="error-icon" />
          <span>{{ error }}</span>
        </div>

        <BaseButton type="submit" variant="primary" :loading="loading">
          Sign In
        </BaseButton>
      </form>
    </BaseCard>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: var(--space-4);
  background: var(--bg-canvas);
  position: relative;
}
.corner-toggle {
  position: absolute;
  top: var(--space-3);
  right: var(--space-3);
}
.login-card {
  width: min(360px, 100%);
  box-shadow: var(--shadow-md);
}
.login-brand {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-1);
}
.brand-mark {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-md);
  background: var(--accent-soft);
  color: var(--accent-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.login-title {
  font-size: var(--text-xl);
}
.login-error {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--status-danger);
  background: color-mix(in srgb, var(--status-danger) 10%, transparent);
  color: var(--status-danger);
  font-size: var(--text-xs);
}
.error-icon {
  flex-shrink: 0;
}
</style>
