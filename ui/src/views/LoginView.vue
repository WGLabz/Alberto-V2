<script setup lang="ts">
import { ref } from 'vue';
import { useRouter } from 'vue-router';
import { Moon, Sun } from 'lucide-vue-next';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore } from '@/stores/auth';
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
      session: {
        id: string;
        device_name: string;
        platform: string;
        last_seen_at: string;
        expires_at: string;
        created_at: string;
      };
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
        <div>
          <h1 class="login-title">Alberto v2</h1>
          <p class="muted">Single-owner Personal AI Butler</p>
        </div>

        <BaseInput v-model="username" label="Username" placeholder="owner" />
        <BaseInput v-model="password" label="Password" type="password" placeholder="••••••••" />

        <p v-if="error" class="login-error" role="alert">{{ error }}</p>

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
}
.login-title {
  font-size: var(--text-xl);
}
.login-error {
  color: var(--status-danger);
  font-size: var(--text-sm);
}
</style>
