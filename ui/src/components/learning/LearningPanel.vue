<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { Check, ChevronDown, ChevronRight, RefreshCw, Sparkles, X } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import { useLearning, type LearningProposal } from '@/composables/useLearning';
import { useUiStore } from '@/stores/ui';

const ui = useUiStore();
const {
  status,
  proposals,
  loading,
  running,
  error,
  refresh,
  runRuminate,
  runMeditate,
  toggleEnabled,
  resolveProposal,
} = useLearning();

const expandedId = ref<string | null>(null);
const draftEdits = ref<Record<string, string>>({});

function toggleExpand(item: LearningProposal) {
  if (expandedId.value === item.id) {
    expandedId.value = null;
    return;
  }
  expandedId.value = item.id;
  if (item.proposed_diff && draftEdits.value[item.id] === undefined) {
    draftEdits.value[item.id] = item.proposed_diff;
  }
}

async function handleRuminate() {
  try {
    const res = await runRuminate();
    ui.showToast(`Ruminate complete: ${Number(res.proposals_saved ?? 0)} proposal(s)`, 'success');
  } catch {
    ui.showToast('Ruminate failed', 'danger');
  }
}

async function handleMeditate() {
  try {
    const res = await runMeditate();
    ui.showToast(`Meditate complete: ${Number(res.proposals_saved ?? 0)} diff(s)`, 'success');
  } catch {
    ui.showToast('Meditate failed', 'danger');
  }
}

async function handleResolve(item: LearningProposal, action: 'approve' | 'dismiss') {
  try {
    const edited =
      action === 'approve' && draftEdits.value[item.id] !== undefined
        ? draftEdits.value[item.id]
        : undefined;
    await resolveProposal(item.id, action, edited);
    if (expandedId.value === item.id) expandedId.value = null;
    ui.showToast(
      action === 'approve' ? 'Proposal approved & applied' : 'Proposal dismissed',
      action === 'approve' ? 'success' : 'info',
    );
  } catch {
    ui.showToast(`Could not ${action} proposal`, 'danger');
  }
}

function hasFileEdit(item: LearningProposal): boolean {
  const edited = draftEdits.value[item.id];
  return Boolean((edited && edited.trim()) || (item.proposed_diff && item.proposed_diff.trim()));
}

function canEditFile(item: LearningProposal): boolean {
  return ['bot_prompt', 'bot_skills', 'bot_soul'].includes(item.target_kind);
}

onMounted(() => {
  void refresh('pending');
});
</script>

<template>
  <div class="learning-panel">
    <div class="lp-toolbar">
      <div class="lp-status">
        <BaseBadge tone="neutral">
          {{ status?.enabled ? 'Nightly 00:30–01:00' : 'Schedule Paused' }}
        </BaseBadge>
        <span class="lp-meta">
          {{ status?.counts.pending ?? 0 }} pending · {{ status?.counts.applied ?? 0 }} applied
        </span>
      </div>
      <div class="lp-actions">
        <BaseButton
          v-if="status"
          size="sm"
          variant="secondary"
          @click="toggleEnabled(!status.enabled)"
        >
          {{ status.enabled ? 'Pause Nightly' : 'Enable Nightly' }}
        </BaseButton>
        <BaseButton
          size="sm"
          variant="secondary"
          :loading="running === 'ruminate'"
          :disabled="running !== null"
          @click="handleRuminate"
        >
          Run Ruminate
        </BaseButton>
        <BaseButton
          size="sm"
          variant="primary"
          :loading="running === 'meditate'"
          :disabled="running !== null"
          @click="handleMeditate"
        >
          <Sparkles :size="13" />
          Run Meditate
        </BaseButton>
        <BaseButton size="sm" :loading="loading" @click="refresh('pending')">
          <RefreshCw :size="13" />
        </BaseButton>
      </div>
    </div>

    <div v-if="status?.last_run_summary" class="lp-last-run">
      Last nightly run ({{ status.last_learning_date || '—' }}): {{ status.last_run_summary }}
    </div>
    <div v-if="error" class="lp-error">{{ error }}</div>

    <div v-if="!loading && proposals.length === 0" class="lp-empty">
      No pending learning proposals. Click <strong>Run Ruminate</strong> to mine recent chats or
      wait for the nightly 00:30–01:00 audit.
    </div>

    <div v-else class="lp-list">
      <div v-for="item in proposals" :key="item.id" class="lp-row-card">
        <button type="button" class="lp-row-head" @click="toggleExpand(item)">
          <span class="lp-chevron">
            <ChevronDown v-if="expandedId === item.id" :size="14" />
            <ChevronRight v-else :size="14" />
          </span>
          <span class="lp-title">{{ item.title }}</span>
          <BaseBadge tone="neutral">{{ item.source }}</BaseBadge>
          <BaseBadge tone="neutral">{{ item.target_kind }}</BaseBadge>
          <span v-if="item.target_id" class="lp-target">{{ item.target_id }}</span>
          <span class="lp-evidence">×{{ item.evidence_count }}</span>
        </button>

        <div v-if="expandedId === item.id" class="lp-row-body">
          <p class="lp-summary">{{ item.summary }}</p>

          <div v-if="item.evidence_quotes?.length" class="lp-quotes">
            <div class="lp-section-label">Evidence</div>
            <blockquote v-for="(q, idx) in item.evidence_quotes" :key="idx" class="lp-quote">
              “{{ q.quote }}”
            </blockquote>
          </div>

          <div v-if="canEditFile(item)" class="lp-editor-wrap">
            <div class="lp-section-label">Proposed file content (editable before apply)</div>
            <textarea
              v-model="draftEdits[item.id]"
              class="lp-textarea"
              rows="8"
              placeholder="Paste or edit the replacement markdown content..."
            />
          </div>

          <div class="lp-row-actions">
            <BaseButton size="sm" variant="primary" @click="handleResolve(item, 'approve')">
              <Check :size="13" />
              {{ canEditFile(item) && hasFileEdit(item) ? 'Approve & Apply' : 'Approve' }}
            </BaseButton>
            <BaseButton size="sm" variant="secondary" @click="handleResolve(item, 'dismiss')">
              <X :size="13" />
              Dismiss
            </BaseButton>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.learning-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.lp-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.lp-status,
.lp-actions,
.lp-row-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.lp-meta,
.lp-last-run,
.lp-target,
.lp-evidence {
  font-size: 12px;
  color: var(--text-muted);
}

.lp-last-run {
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--surface-subtle);
}

.lp-error {
  font-size: 12px;
  color: var(--danger, #dc2626);
  padding: 6px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
}

.lp-empty {
  padding: 20px;
  text-align: center;
  font-size: 13px;
  color: var(--text-muted);
  border: 1px dashed var(--border-subtle);
  border-radius: 10px;
}

.lp-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.lp-row-card {
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--surface-card);
  overflow: hidden;
}

.lp-row-head {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  background: transparent;
  border: 0;
  color: var(--text-primary);
  cursor: pointer;
  text-align: left;
}

.lp-row-head:hover {
  background: var(--surface-hover);
}

.lp-chevron {
  display: inline-flex;
  color: var(--text-muted);
}

.lp-title {
  flex: 1;
  font-size: 13px;
  font-weight: 600;
  min-width: 140px;
}

.lp-evidence {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.lp-row-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 0 12px 12px 34px;
  border-top: 1px solid var(--border-subtle);
}

.lp-summary {
  margin: 10px 0 0;
  font-size: 13px;
  line-height: 1.45;
  color: var(--text-secondary);
}

.lp-section-label {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-muted);
  margin-bottom: 4px;
}

.lp-quote {
  margin: 0 0 4px;
  padding: 6px 10px;
  border-left: 2px solid var(--border-subtle);
  background: var(--surface-subtle);
  font-size: 12px;
  color: var(--text-secondary);
  border-radius: 0 6px 6px 0;
}

.lp-textarea {
  width: 100%;
  box-sizing: border-box;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  line-height: 1.45;
  padding: 8px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--surface-input, var(--surface-subtle));
  color: var(--text-primary);
  resize: vertical;
}
</style>
