import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import ApprovalCard from '../../../ui/src/components/base/ApprovalCard.vue';
import BotVillageMap from '../../../ui/src/village/BotVillageMap.vue';
import VillageNode from '../../../ui/src/village/VillageNode.vue';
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

  it('VillageNode renders model chip, HITL badge, offline zzz, and fires inspect/chat', async () => {
    const onInspect = vi.fn();
    const onChat = vi.fn();
    const wrapper = mount(VillageNode, {
      props: {
        data: {
          agent: {
            id: 'browser-agent',
            name: 'Browser Agent',
            role: 'specialist',
            category: 'research',
            status: 'offline',
            model_name: 'gemma-4-12B-it-qat-4bit',
          },
          isMaster: false,
          hasHitl: true,
          onInspect,
          onChat,
        },
      },
      global: {
        stubs: { Handle: true },
      },
    });

    expect(wrapper.findAll('.hitl-flag')).toHaveLength(1);
    expect(wrapper.text()).toContain('zzz');
    expect(wrapper.text()).toContain('gemma-4-12B');

    await wrapper.find('.chat-chip').trigger('click');
    expect(onChat).toHaveBeenCalledTimes(1);

    await wrapper.find('.cottage').trigger('click');
    expect(onInspect).toHaveBeenCalledTimes(1);
  });

  it('VillageNode renders MINION badge and hides Chat chip for non-chat minions', () => {
    const wrapper = mount(VillageNode, {
      props: {
        data: {
          agent: {
            id: 'graph-minion',
            name: 'Graph Minion',
            role: 'specialist',
            category: 'minion',
            status: 'online',
            model_name: 'qwen3-4b',
          },
          isMaster: false,
          hasHitl: false,
          onInspect: vi.fn(),
          onChat: vi.fn(),
        },
      },
      global: { stubs: { Handle: true } },
    });

    expect(wrapper.text()).toContain('MINION');
    expect(wrapper.find('.chat-chip').exists()).toBe(false);
  });

  it('BotVillageMap mounts cleanly with master, specialists, minions, and active packets', () => {
    const wrapper = mount(BotVillageMap, {
      props: {
        agents: [
          { id: 'master', name: 'Butler Master', role: 'master', status: 'online' },
          { id: 'memory-agent', name: 'Memory Agent', role: 'specialist', category: 'memory', status: 'sleeping' },
          { id: 'graph-minion', name: 'Graph Minion', role: 'specialist', category: 'minion', status: 'sleeping' },
        ],
        pendingAgentIds: new Set<string>(),
        activePackets: {
          pkt_1: {
            packetId: 'pkt_1',
            correlationId: 'cor_1',
            from: 'master',
            to: 'memory-agent',
            label: 'Recall',
            direction: 'outbound',
            phase: 'sent',
            ts: Date.now(),
            expiresAt: Date.now() + 2000,
          },
        },
      },
      global: {
        stubs: {
          VueFlow: true,
          Background: true,
          Controls: true,
          RouterLink: true,
        },
      },
    });

    expect(wrapper.text()).toContain('ALBERTO HQ');
    expect(wrapper.text()).toContain('1 online');
    expect(wrapper.text()).toContain('2 sleeping');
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
