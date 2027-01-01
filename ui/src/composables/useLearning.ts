import { ref } from 'vue';
import { useApi } from './useApi';

export interface LearningQuote {
  quote: string;
  session_id?: string;
  ts?: string;
}

export interface LearningProposal {
  id: string;
  dedup_key: string;
  source: 'reflect' | 'ruminate' | 'meditate';
  target_kind:
    | 'bot_prompt'
    | 'bot_skills'
    | 'bot_soul'
    | 'person_personality'
    | 'structural_gap'
    | 'memory_prune';
  target_id: string | null;
  title: string;
  summary: string;
  evidence_count: number;
  evidence_quotes: LearningQuote[];
  proposed_diff: string | null;
  status: 'pending' | 'approved' | 'dismissed' | 'applied';
  scope: string;
  owner_user_id: string | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface LearningStatus {
  enabled: boolean;
  is_running: boolean;
  schedule_window: string;
  last_learning_date: string | null;
  last_run_at: string | null;
  last_run_summary: string;
  last_error: string;
  counts: {
    pending: number;
    approved: number;
    applied: number;
    dismissed: number;
  };
  pending_by_source: Record<string, number>;
}

export function useLearning() {
  const { request } = useApi();
  const status = ref<LearningStatus | null>(null);
  const proposals = ref<LearningProposal[]>([]);
  const loading = ref(false);
  const running = ref<'ruminate' | 'meditate' | null>(null);
  const error = ref<string | null>(null);

  async function refresh(statusFilter: string = 'pending') {
    loading.value = true;
    error.value = null;
    try {
      const [st, res] = await Promise.all([
        request<LearningStatus>('/learning/status'),
        request<{ items: LearningProposal[]; count: number }>(
          `/learning/proposals?status=${encodeURIComponent(statusFilter)}&limit=100`,
        ),
      ]);
      status.value = st;
      proposals.value = res.items || [];
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to load learning proposals';
    } finally {
      loading.value = false;
    }
  }

  async function runRuminate(agentId?: string) {
    running.value = 'ruminate';
    error.value = null;
    try {
      const res = await request<Record<string, unknown>>('/learning/ruminate', {
        method: 'POST',
        body: JSON.stringify({ agent_id: agentId || null, days: 30, min_frequency: 2 }),
      });
      await refresh('pending');
      return res;
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Ruminate run failed';
      throw err;
    } finally {
      running.value = null;
    }
  }

  async function runMeditate(agentId?: string) {
    running.value = 'meditate';
    error.value = null;
    try {
      const res = await request<Record<string, unknown>>('/learning/meditate', {
        method: 'POST',
        body: JSON.stringify({ agent_id: agentId || null, include_oob: false, min_evidence: 2 }),
      });
      await refresh('pending');
      return res;
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Meditate audit failed';
      throw err;
    } finally {
      running.value = null;
    }
  }

  async function toggleEnabled(enabled: boolean) {
    error.value = null;
    try {
      status.value = await request<LearningStatus>('/learning/settings', {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      });
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to update setting';
    }
  }

  async function resolveProposal(
    id: string,
    action: 'approve' | 'dismiss',
    editedContent?: string,
  ) {
    error.value = null;
    try {
      await request(`/learning/proposals/${encodeURIComponent(id)}/resolve`, {
        method: 'POST',
        body: JSON.stringify({
          action,
          edited_content: editedContent ?? null,
        }),
      });
      await refresh('pending');
    } catch (err) {
      error.value = err instanceof Error ? err.message : `Failed to ${action} proposal`;
      throw err;
    }
  }

  return {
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
  };
}
