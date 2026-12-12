<script setup lang="ts">
import { computed } from 'vue';
import { useRouter } from 'vue-router';
import { AlertTriangle, Play, RefreshCw, Settings, X } from 'lucide-vue-next';
import BaseButton from './BaseButton.vue';

const props = defineProps<{
  code?: string;
  message: string;
  agentId?: string;
  retrying?: boolean;
}>();

const emit = defineEmits<{
  (e: 'retry'): void;
  (e: 'start-bot', agentId: string): void;
  (e: 'dismiss'): void;
}>();

const router = useRouter();

const isInferenceUnreachable = computed(
  () =>
    props.code === 'INFERENCE_UNREACHABLE' ||
    props.message.toLowerCase().includes('omlx') ||
    props.message.toLowerCase().includes('unreachable'),
);
const isAgentOffline = computed(
  () =>
    props.code === 'AGENT_OFFLINE' ||
    props.message.toLowerCase().includes('offline'),
);
</script>

<template>
  <div class="err-banner" role="alert">
    <AlertTriangle :size="16" class="err-icon" />
    <div class="err-body">
      <p class="err-msg">{{ message }}</p>
      <div class="err-actions">
        <BaseButton
          v-if="isAgentOffline && agentId"
          variant="primary"
          size="sm"
          :loading="retrying"
          @click="emit('start-bot', agentId)"
        >
          <Play :size="13" />
          Start Bot
        </BaseButton>
        <BaseButton
          v-if="isInferenceUnreachable"
          variant="secondary"
          size="sm"
          @click="void router.push('/settings')"
        >
          <Settings :size="13" />
          Open Settings
        </BaseButton>
        <BaseButton variant="secondary" size="sm" :loading="retrying" @click="emit('retry')">
          <RefreshCw :size="13" />
          Retry
        </BaseButton>
      </div>
    </div>
    <button type="button" class="err-close" aria-label="Dismiss error" @click="emit('dismiss')">
      <X :size="14" />
    </button>
  </div>
</template>

<style scoped>
.err-banner {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--status-danger);
  background: color-mix(in srgb, var(--status-danger) 10%, var(--bg-surface));
}
.err-icon {
  color: var(--status-danger);
  flex-shrink: 0;
  margin-top: 2px;
}
.err-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.err-msg {
  font-size: var(--text-sm);
  color: var(--text-primary);
}
.err-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.err-close {
  border: none;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  padding: 2px;
  border-radius: var(--radius-sm);
}
.err-close:hover {
  color: var(--text-primary);
  background: var(--bg-elevated);
}
</style>
