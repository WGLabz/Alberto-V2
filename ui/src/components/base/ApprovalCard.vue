<script setup lang="ts">
import { computed, ref } from 'vue';
import BaseBadge from './BaseBadge.vue';
import BaseButton from './BaseButton.vue';
import BaseCard from './BaseCard.vue';

export interface ApprovalItem {
  id: string;
  agent_id: string;
  tool_name: string;
  tool_args_json: string;
  tool_args_hash: string;
  reason?: string;
  status: string;
  expires_at: string;
}

const props = defineProps<{
  approval: ApprovalItem;
  busy?: boolean;
}>();

const emit = defineEmits<{
  (e: 'decide', payload: { id: string; decision: 'approved' | 'denied'; tool_args_hash: string }): void;
}>();

const expanded = ref(false);

const formattedArgs = computed(() => {
  try {
    return JSON.stringify(JSON.parse(props.approval.tool_args_json || '{}'), null, 2);
  } catch {
    return props.approval.tool_args_json;
  }
});

const remainingText = computed(() => {
  const diffSec = Math.floor((Date.parse(props.approval.expires_at) - Date.now()) / 1000);
  if (Number.isNaN(diffSec)) return props.approval.expires_at;
  if (diffSec <= 0) return 'Expired';
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return `${mins}m ${secs}s left`;
});
</script>

<template>
  <BaseCard class="approval-card">
    <div class="row-between">
      <div class="row">
        <BaseBadge tone="approval">HITL</BaseBadge>
        <strong class="mono">{{ approval.tool_name }}</strong>
        <span class="muted">via {{ approval.agent_id }}</span>
      </div>
      <span class="muted mono">{{ remainingText }}</span>
    </div>

    <p v-if="approval.reason" class="muted reason">{{ approval.reason }}</p>

    <div class="args-wrap">
      <button class="toggle-args" type="button" @click="expanded = !expanded">
        {{ expanded ? 'Hide' : 'Show' }} tool arguments
      </button>
      <pre v-if="expanded" class="args-pre mono">{{ formattedArgs }}</pre>
    </div>

    <div v-if="approval.status === 'pending'" class="row actions">
      <BaseButton
        variant="primary"
        size="sm"
        :loading="busy"
        @click="emit('decide', { id: approval.id, decision: 'approved', tool_args_hash: approval.tool_args_hash })"
      >
        Approve
      </BaseButton>
      <BaseButton
        variant="danger"
        size="sm"
        :loading="busy"
        @click="emit('decide', { id: approval.id, decision: 'denied', tool_args_hash: approval.tool_args_hash })"
      >
        Deny
      </BaseButton>
    </div>
    <BaseBadge v-else :tone="approval.status === 'approved' ? 'online' : 'danger'">
      {{ approval.status }}
    </BaseBadge>
  </BaseCard>
</template>

<style scoped>
.approval-card {
  border-left: 3px solid var(--status-approval);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.reason {
  margin-top: var(--space-1);
}
.toggle-args {
  background: none;
  border: none;
  padding: 0;
  color: var(--accent-primary);
  font-size: var(--text-xs);
  cursor: pointer;
}
.args-pre {
  margin: var(--space-2) 0 0;
  padding: var(--space-2);
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  overflow-x: auto;
}
.actions {
  margin-top: var(--space-1);
}
</style>
