import { describe, it, expect, beforeEach, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import HelpersView from '../../../ui/src/views/HelpersView.vue';

const mockRequest = vi.fn();

vi.mock('@/composables/useApi', () => ({
  useApi: () => ({ request: mockRequest }),
}));

describe('Tool Shed (HelpersView)', () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    mockRequest.mockReset();
  });

  it('loads OOB helpers and runs selected helper in sandbox', async () => {
    mockRequest.mockImplementation(async (path: string) => {
      if (path === '/api/v1/helpers') {
        return {
          deno_available: true,
          items: [
            {
              id: 'json_to_md_table',
              name: 'JSON to Markdown Table',
              summary: 'Convert JSON array to Markdown table.',
              builtin: true,
              lifecycle_status: 'active',
              code_source: 'function run(i) { return "| a |"; }',
              input_schema: { type: 'object', properties: {} },
              updated_at: '2026-12-07T00:00:00Z',
            },
          ],
        };
      }
      if (path === '/api/v1/helpers/json_to_md_table/run') {
        return {
          ok: true,
          helper_id: 'json_to_md_table',
          output: '| a |\n| --- |\n| 1 |',
          duration_ms: 5.1,
        };
      }
      return {};
    });

    const wrapper = mount(HelpersView);
    await flushPromises();

    expect(wrapper.text()).toContain('JSON to Markdown Table');
    expect(wrapper.text()).toContain('Deno · 0 perms · 2s');

    const sandboxTab = wrapper.findAll('button').find((b) => b.text().includes('Test Sandbox'));
    expect(sandboxTab).toBeDefined();
    await sandboxTab!.trigger('click');
    await flushPromises();

    await wrapper.find('[data-testid="run-helper-btn"]').trigger('click');
    await flushPromises();

    expect(wrapper.find('[data-testid="helper-run-output"]').text()).toContain('| a |');
  });
});
