import { ref } from 'vue';
import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import HarvestTab from '../../../ui/src/components/observability/harvest/HarvestTab.vue';

const mockRequest = vi.fn();
const mockWsEvents = ref([
  {
    v: 1,
    event_id: 1,
    type: 'harvest.run_progress',
    ts: '2026-12-30T10:00:01Z',
    data: { run_id: 'hrun_01', seq: 2, stage: 'enrich', status: 'ok', tool_name: 'geocode' },
  },
]);

vi.mock('@/composables/useApi', () => ({
  useApi: () => ({
    request: mockRequest,
  }),
}));

vi.mock('@/composables/useVillageWs', () => ({
  useVillageWs: () => ({
    events: mockWsEvents,
    connected: ref(true),
  }),
}));

describe('HarvestTab (P7-18)', () => {
  it('renders KPIs, runs table, integrations, recipes, and opens run detail drawer', async () => {
    setActivePinia(createPinia());

    mockRequest.mockImplementation((url: string) => {
      if (url === '/api/v1/harvest/status') {
        return Promise.resolve({
          enabled: false,
          is_running: false,
          paused_hours: '01:00-06:00',
          last_run: null,
          next_due: null,
          backlog_clusters: 2,
          recipes_summary: { total: 1, active: 1, disabled: 0, auth_required: 0, unsweepable: 0 },
          failing_recipes: [],
          totals_24h: {
            runs: 1,
            calls: 4,
            added: 3,
            changed: 1,
            removed: 0,
            entities_saved: 2,
            facts_saved: 5,
            conflicts: 1,
          },
          recall_kpi: { total_turns: 10, harvest_turns: 4, hit_rate: 0.4 },
        });
      }
      if (url.startsWith('/api/v1/harvest/runs?')) {
        return Promise.resolve({
          items: [
            {
              run_id: 'hrun_01',
              trigger: 'manual',
              started_at: '2026-12-30T10:00:00Z',
              duration_ms: 420,
              status: 'ok',
              recipes: 1,
              calls: 4,
              workers_woken: 1,
              items_seen: 10,
              added: 3,
              changed: 1,
              removed: 0,
              skipped_fast: 0,
              clusters: 2,
              minion_calls: 1,
              entities_saved: 2,
              facts_saved: 5,
              conflicts: 1,
              backlog_clusters: 0,
              memory_decision: 'extracted',
            },
          ],
        });
      }
      if (url === '/api/v1/harvest/recipes') {
        return Promise.resolve({
          items: [
            {
              recipe_id: 'hrec_1',
              agent_id: 'gcal-1',
              tool_name: 'list_events',
              source: 'template',
              interval_sec: 300,
              volatility: 'slow',
              wake_policy: 'wake',
              scope: 'user',
              enabled: 1,
              status: 'active',
              fail_count: 0,
            },
          ],
        });
      }
      if (url === '/api/v1/harvest/runs/hrun_01') {
        return Promise.resolve({
          run: {
            run_id: 'hrun_01',
            trigger: 'manual',
            started_at: '2026-12-30T10:00:00Z',
            duration_ms: 420,
            status: 'ok',
            added: 3,
            changed: 1,
            removed: 0,
            entities_saved: 2,
            facts_saved: 5,
            conflicts: 1,
            backlog_clusters: 0,
            memory_decision: 'extracted',
          },
          steps: [
            {
              run_id: 'hrun_01',
              seq: 1,
              stage: 'call',
              agent_id: 'gcal-1',
              tool_name: 'list_events',
              status: 'ok',
              started_at: '2026-12-30T10:00:00Z',
              duration_ms: 120,
            },
          ],
        });
      }
      if (url === '/api/v1/harvest/runs/hrun_01/bundle') {
        return Promise.resolve({
          bundle: {
            clusters: [
              {
                cluster_id: 'hcl_1',
                contributing_agents: ['gcal-1', 'gmail-1'],
                matched_entity_ids: ['ent_rao'],
                strong_keys: { email: ['rao@clinic.org'] },
              },
            ],
            digests: [
              {
                agent_id: 'gmail-1',
                digest_kind: 'email',
                counts: { critical_unread: 2, noise_skipped: 7 },
              },
            ],
          },
        });
      }
      return Promise.resolve({});
    });

    const wrapper = mount(HarvestTab, {
      global: { stubs: { teleport: true } },
    });
    await flushPromises();

    expect(wrapper.text()).toContain('Auto-Schedule');
    expect(wrapper.text()).toContain('Paused');
    expect(wrapper.text()).toContain('40%');
    expect(wrapper.text()).toContain('gcal-1');
    expect(wrapper.text()).toContain('list_events');
    expect(wrapper.text()).toContain('Step #2');
    expect(wrapper.text()).toContain('enrich');

    await wrapper.find('.ht-row').trigger('click');
    await flushPromises();

    expect(wrapper.text()).toContain('Harvest Run hrun_01');
    expect(wrapper.text()).toContain('rao@clinic.org');
    expect(wrapper.text()).toContain('Digest');
  });
});
