import { describe, it, expect, beforeEach, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import KnowledgeGraphExplorer from '../../../ui/src/components/memory/KnowledgeGraphExplorer.vue';

const mockRequest = vi.fn();

vi.mock('@/composables/useApi', () => ({
  useApi: () => ({ request: mockRequest }),
}));

describe('KnowledgeGraphExplorer (P4-M4-01)', () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    mockRequest.mockReset();
  });

  it('loads graph snapshot and re-queries with as_of when bi-temporal slider moves', async () => {
    mockRequest.mockImplementation(async (path: string) => {
      if (path.includes('as_of=2026-01-10T12%3A00%3A00.000000Z')) {
        return {
          as_of: '2026-01-10T12:00:00.000000Z',
          entity_id: null,
          nodes: [
            {
              id: 'ent_alice',
              label: 'Alice',
              entity_type: 'Person',
              summary: 'Lives in Austin',
              fact_count: 1,
              active_fact_count: 1,
            },
          ],
          edges: [],
          facts: [
            {
              id: 'fact_1',
              predicate: 'lives_in',
              subject_id: 'ent_alice',
              object_id: '',
              statement: 'Alice lives in Austin',
              status: 'superseded',
              source_tier: 1,
              confidence: 0.95,
              recorded_at: '2026-01-10T12:00:00.000000Z',
              superseded_at: '2026-02-09T12:00:00.000000Z',
              active_at_as_of: true,
            },
          ],
          timeline_points: [
            '2026-01-10T12:00:00.000000Z',
            '2026-02-09T12:00:00.000000Z',
          ],
        };
      }
      return {
        as_of: null,
        entity_id: null,
        nodes: [
          {
            id: 'ent_alice',
            label: 'Alice',
            entity_type: 'Person',
            summary: 'Lives in Bengaluru',
            fact_count: 2,
            active_fact_count: 1,
          },
        ],
        edges: [],
        facts: [
          {
            id: 'fact_2',
            predicate: 'lives_in',
            subject_id: 'ent_alice',
            object_id: '',
            statement: 'Alice lives in Bengaluru',
            status: 'active',
            source_tier: 1,
            confidence: 0.95,
            recorded_at: '2026-02-09T12:00:00.000000Z',
            superseded_at: null,
            active_at_as_of: true,
          },
        ],
        timeline_points: [
          '2026-01-10T12:00:00.000000Z',
          '2026-02-09T12:00:00.000000Z',
        ],
      };
    });

    const wrapper = mount(KnowledgeGraphExplorer, {
      global: {
        stubs: {
          VueFlow: { template: '<div class="vue-flow-stub"><slot /></div>' },
          Background: true,
          Controls: true,
        },
      },
    });
    await flushPromises();

    expect(wrapper.find('[data-testid="timeline-readout"]').text()).toContain('Live (Now)');
    expect(wrapper.text()).toContain('1 entities');

    // Slide back to T1 (index 0)
    const slider = wrapper.find('[data-testid="bitemporal-slider"]');
    await slider.setValue('0');
    await flushPromises();

    expect(wrapper.find('[data-testid="timeline-readout"]').text()).toContain('2026-01-10');
    const emitted = wrapper.emitted('snapshot-loaded');
    expect(emitted).toBeTruthy();
    const lastSnap = emitted![emitted!.length - 1][0] as { facts: Array<{ statement: string }> };
    expect(lastSnap.facts[0].statement).toContain('Alice lives in Austin');
  });
});
