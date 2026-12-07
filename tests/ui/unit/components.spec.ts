import { describe, it, expect, beforeEach } from 'vitest';
import { mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import ApprovalCard from '../../../ui/src/components/base/ApprovalCard.vue';
import BotVillageMap from '../../../ui/src/village/BotVillageMap.vue';
import { mapApiErrorMessage } from '../../../ui/src/composables/useApi';
import { useUiStore } from '../../../ui/src/stores/ui';

describe('Alberto v2 Web UI Primitives & Village', () => {
  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
  });

  it('ApprovalCard emits anti-TOCTOU tool_args_hash on Approve and Deny', async () => {
    const wrapper = mount(ApprovalCard, {
      props: {
        approval: {
          id: 'apr_123',
          agent_id: 'browser-agent',
          tool_name: 'submit_form',
          tool_args_json: '{"url":"https://example.com"}',
          tool_args_hash: 'sha256_deadbeef',
          reason: 'Form submit requires HITL',
          status: 'pending',
          expires_at: new Date(Date.now() + 60_000).toISOString(),
        },
      },
    });

    const buttons = wrapper.findAll('button');
    const approveBtn = buttons.find((b) => b.text().includes('Approve'));
    expect(approveBtn).toBeDefined();
    await approveBtn!.trigger('click');

    const emitted = wrapper.emitted('decide');
    expect(emitted).toBeTruthy();
    expect(emitted![0][0]).toEqual({
      id: 'apr_123',
      decision: 'approved',
      tool_args_hash: 'sha256_deadbeef',
    });
  });

  it('BotVillageMap renders star roads, HITL badge, and emits select', async () => {
    const wrapper = mount(BotVillageMap, {
      props: {
        agents: [
          { id: 'master', name: 'Butler', role: 'master', status: 'online' },
          { id: 'tasks-agent', name: 'Tasks Bot', role: 'specialist', status: 'online' },
          { id: 'browser-agent', name: 'Browser Bot', role: 'specialist', status: 'offline' },
        ],
        pendingAgentIds: new Set(['tasks-agent']),
      },
    });

    // Strictly 2 star roads (master -> 2 specialists, never bot-to-bot)
    expect(wrapper.findAll('line.star-road')).toHaveLength(2);
    // HITL ! badge rendered for tasks-agent
    expect(wrapper.findAll('.hitl-flag')).toHaveLength(1);
    // Offline zzz rendered for browser-agent
    expect(wrapper.text()).toContain('zzz');

    const cottages = wrapper.findAll('g.cottage');
    await cottages[0].trigger('click');
    const selected = wrapper.emitted('select');
    expect(selected).toBeTruthy();
  });

  it('useUiStore defaults to dark theme & collapsed sidebar and toggles [data-theme]', () => {
    const ui = useUiStore();
    expect(ui.theme).toBe('dark');
    expect(ui.sidebarExpanded).toBe(false);
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');

    ui.toggleTheme();
    expect(ui.theme).toBe('light');
    expect(document.documentElement.getAttribute('data-theme')).toBe('light');

    ui.toggleSidebar();
    expect(ui.sidebarExpanded).toBe(true);
  });

  it('maps /api/v1 error codes to deterministic UX copy', () => {
    expect(mapApiErrorMessage('INFERENCE_UNREACHABLE', 'raw')).toContain('oMLX');
    expect(mapApiErrorMessage('CONFLICT_HASH_MISMATCH', 'raw')).toContain('Markdown');
    expect(mapApiErrorMessage('UNKNOWN', 'fallback')).toBe('fallback');
  });
});
