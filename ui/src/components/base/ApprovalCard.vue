<script setup lang="ts">
import { computed, ref } from 'vue';
import BaseBadge from './BaseBadge.vue';
import BaseButton from './BaseButton.vue';
import BaseCard from './BaseCard.vue';

export interface ApprovalItem {
  id: string;
  agent_id: string;
  agent_name?: string;
  tool_name: string;
  tool_args_json: string;
  tool_args_hash: string;
  reason?: string;
  status: string;
  expires_at: string;
  created_at?: string | null;
  resolved_at?: string | null;
  decided_by?: string | null;
  decided_at?: string | null;
}

const props = defineProps<{
  approval: ApprovalItem;
  busy?: boolean;
}>();

const emit = defineEmits<{
  (e: 'decide', payload: { id: string; decision: 'approved' | 'denied'; tool_args_hash: string }): void;
}>();

const expanded = ref(false);

function humanizeToolName(raw: string): string {
  const stripped = raw.replace(/^mcp__[^_]+__/i, '').replace(/^[a-z0-9-]+[:./]/i, '');
  const words = stripped
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/[_-]+/g, ' ')
    .trim();
  if (!words) return raw;
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function humanizeKey(raw: string): string {
  const words = raw
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/[_-]+/g, ' ')
    .trim();
  if (!words) return raw;
  return words
    .split(/\s+/)
    .map((w, idx) => {
      const upper = w.toUpperCase();
      if (['ID', 'URL', 'URI', 'HTML', 'PDF', 'API', 'TO', 'CC', 'BCC'].includes(upper)) {
        return upper;
      }
      return idx === 0 ? w.charAt(0).toUpperCase() + w.slice(1).toLowerCase() : w.toLowerCase();
    })
    .join(' ');
}

function formatParamValue(val: unknown): string {
  if (val === null || val === undefined) return '';
  if (typeof val === 'string') return val.length > 180 ? `${val.slice(0, 177)}…` : val;
  if (typeof val === 'number' || typeof val === 'boolean') return String(val);
  if (Array.isArray(val)) {
    const joined = val.map((v) => (typeof v === 'object' ? JSON.stringify(v) : String(v))).join(', ');
    return joined.length > 180 ? `${joined.slice(0, 177)}…` : joined;
  }
  const s = JSON.stringify(val);
  return s.length > 180 ? `${s.slice(0, 177)}…` : s;
}

const agentLabel = computed(() => props.approval.agent_name || props.approval.agent_id);
const actionTitle = computed(() => humanizeToolName(props.approval.tool_name));

const parsedParams = computed<Array<{ label: string; value: string }>>(() => {
  try {
    const obj = JSON.parse(props.approval.tool_args_json || '{}');
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return [];
    return Object.entries(obj as Record<string, unknown>)
      .map(([k, v]) => ({ label: humanizeKey(k), value: formatParamValue(v) }))
      .filter((p) => p.value.length > 0)
      .slice(0, 6);
  } catch {
    return [];
  }
});

const formattedArgs = computed(() => {
  try {
    return JSON.stringify(JSON.parse(props.approval.tool_args_json || '{}'), null, 2);
  } catch {
    return props.approval.tool_args_json;
  }
});

const explanationText = computed(() => {
  const raw = (props.approval.reason || '').trim();
  if (raw) return raw;
  return 'This action can modify data or interact with an external service, so Alberto paused for your confirmation before continuing.';
});

const isExpired = computed(() => {
  if (props.approval.status === 'expired') return true;
  const ts = Date.parse(props.approval.expires_at);
  return !Number.isNaN(ts) && ts <= Date.now();
});

const remainingText = computed(() => {
  const diffSec = Math.floor((Date.parse(props.approval.expires_at) - Date.now()) / 1000);
  if (Number.isNaN(diffSec)) return props.approval.expires_at;
  if (diffSec <= 0) return 'Expired';
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return mins > 0 ? `Expires in ${mins}m ${secs}s` : `Expires in ${secs}s`;
});

const statusLabel = computed(() => {
  if (isExpired.value) return 'Expired';
  if (props.approval.status === 'approved') return 'Approved';
  if (props.approval.status === 'denied') return 'Denied';
  if (props.approval.status === 'schema_changed') return 'Invalidated';
  return props.approval.status;
});

const statusTone = computed<'online' | 'danger' | 'offline' | 'neutral'>(() => {
  if (isExpired.value) return 'offline';
  if (props.approval.status === 'approved') return 'online';
  if (props.approval.status === 'denied') return 'danger';
  return 'neutral';
});
</script>

<template>
  <BaseCard class="approval-card" :class="{ expired: isExpired }">
    <div class="row-between header-row">
      <div class="row title-row">
        <BaseBadge :tone="isExpired ? 'offline' : 'approval'">
          {{ isExpired ? 'Expired' : 'Needs Approval' }}
        </BaseBadge>
        <strong class="action-headline">
          {{ agentLabel }} wants to run {{ actionTitle }}
        </strong>
      </div>
      <span class="muted expiry-label">{{ remainingText }}</span>
    </div>

    <p class="reason">{{ explanationText }}</p>

    <dl v-if="parsedParams.length > 0" class="param-grid">
      <template v-for="p in parsedParams" :key="p.label">
        <dt class="param-key">{{ p.label }}</dt>
        <dd class="param-val">{{ p.value }}</dd>
      </template>
    </dl>

    <div class="args-wrap">
      <button class="toggle-args" type="button" @click="expanded = !expanded">
        {{ expanded ? 'Hide' : 'Show' }} technical details ({{ approval.tool_name }})
      </button>
      <pre v-if="expanded" class="args-pre mono">{{ formattedArgs }}</pre>
    </div>

    <div v-if="approval.status === 'pending' && !isExpired" class="row actions">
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
    <div v-else class="row">
      <BaseBadge :tone="statusTone">{{ statusLabel }}</BaseBadge>
    </div>
  </BaseCard>
</template>

<style scoped>
.approval-card {
  border-left: 3px solid var(--status-approval);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.approval-card.expired {
  border-left-color: var(--border-strong, var(--border));
  opacity: 0.85;
}
.header-row {
  gap: var(--space-2);
  flex-wrap: wrap;
}
.title-row {
  gap: var(--space-2);
  flex-wrap: wrap;
}
.action-headline {
  font-size: var(--text-md, 14px);
  color: var(--text-primary, var(--text));
}
.expiry-label {
  font-size: var(--text-xs);
  white-space: nowrap;
}
.reason {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: 1.45;
}
.param-grid {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 4px 12px;
  margin: 0;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
}
.param-key {
  font-weight: 600;
  color: var(--text-secondary);
  white-space: nowrap;
}
.param-val {
  margin: 0;
  color: var(--text-primary, var(--text));
  word-break: break-word;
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
