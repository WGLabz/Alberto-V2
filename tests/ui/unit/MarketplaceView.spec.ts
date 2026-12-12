import { describe, it, expect, beforeEach, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import MarketplaceView from '../../../ui/src/views/MarketplaceView.vue';

const mockRequest = vi.fn();

vi.mock('@/composables/useApi', () => ({
  useApi: () => ({ request: mockRequest }),
}));

const CATALOG_FIXTURE = {
  etag: '"abc123"',
  items: [
    {
      provider_id: 'gmail',
      name: 'Gmail',
      description: 'Triage inbox threads with HITL approval.',
      icon: 'mail',
      category: 'communication',
      trust_zone: 'untrusted_input',
      auth_method: 'oauth2_pkce',
      optional: false,
      multi_instance: true,
      default_display_label: 'Personal Gmail',
      default_transport: 'http',
      default_url: 'http://127.0.0.1:8103/mcp',
      default_command: null,
      default_args: [],
      default_headers: { Authorization: 'Bearer ${OAUTH_ACCESS_TOKEN}' },
      default_env: {},
      config_fields: [
        {
          key: 'ACCOUNT_EMAIL',
          label: 'Account Email',
          placeholder: 'you@gmail.com',
          required: false,
          secret: false,
          help_text: '',
        },
      ],
      secret_fields: [
        {
          key: 'OAUTH_ACCESS_TOKEN',
          label: 'OAuth Access Token',
          placeholder: 'ya29....',
          required: false,
          secret: true,
          help_text: 'Stored encrypted in vault.db',
        },
      ],
      setup_hint: 'Runs in untrusted_input zone.',
    },
    {
      provider_id: 'home_assistant',
      name: 'Home Assistant',
      description: 'Optional smart-home specialist.',
      icon: 'home',
      category: 'smart_home',
      trust_zone: 'trusted_local',
      auth_method: 'bearer',
      optional: true,
      multi_instance: true,
      default_display_label: 'Home Assistant',
      default_transport: 'http',
      default_url: 'http://homeassistant.local:8123/mcp_server/sse',
      default_command: null,
      default_args: [],
      default_headers: { Authorization: 'Bearer ${HA_LONG_LIVED_TOKEN}' },
      default_env: {},
      config_fields: [],
      secret_fields: [
        {
          key: 'HA_LONG_LIVED_TOKEN',
          label: 'Long-Lived Access Token',
          placeholder: 'eyJ...',
          required: true,
          secret: true,
          help_text: '',
        },
      ],
      setup_hint: 'Enable built-in MCP server.',
    },
  ],
};

describe('MarketplaceView (BKL-01 Provider Presets)', () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    mockRequest.mockReset();
  });

  it('renders preset gallery, populates wizard on select, and submits preset payload with secrets', async () => {
    mockRequest.mockImplementation(async (path: string, init?: { method?: string }) => {
      if (path === '/api/v1/integrations/catalog') {
        return CATALOG_FIXTURE;
      }
      if (path === '/api/v1/integrations' && (!init || !init.method || init.method === 'GET')) {
        return { items: [] };
      }
      if (path === '/api/v1/integrations' && init?.method === 'POST') {
        return { agent_id: 'agt_ha_01' };
      }
      return {};
    });

    const wrapper = mount(MarketplaceView, {
      global: { stubs: { teleport: true } },
    });
    await flushPromises();

    // Main view shows empty state until "+ Add Integration" is clicked
    expect(wrapper.text()).toContain('No integrations configured yet');
    await wrapper.find('[data-testid="add-integration-btn"]').trigger('click');
    await flushPromises();

    expect(wrapper.text()).toContain('All Categories');
    expect(wrapper.text()).toContain('Gmail');
    expect(wrapper.text()).toContain('Home Assistant');
    expect(wrapper.text()).toContain('Optional');

    // Click "Configure" on Home Assistant card
    const haCard = wrapper.findAll('.preset-card').find((c) => c.text().includes('Home Assistant'));
    expect(haCard).toBeDefined();
    await haCard!.find('button').trigger('click');
    await flushPromises();

    expect(wrapper.text()).toContain('Configure Home Assistant');
    const secretInput = wrapper.find('input[type="password"]');
    expect(secretInput.exists()).toBe(true);
    await secretInput.setValue('ha-long-lived-secret');

    // Submit provisioning wizard
    const submitBtn = wrapper
      .findAll('button')
      .find((b) => b.text().includes('Provision Specialist'));
    expect(submitBtn).toBeDefined();
    await wrapper.find('form').trigger('submit');
    await flushPromises();

    const postCall = mockRequest.mock.calls.find(
      ([p, init]) => p === '/api/v1/integrations' && init?.method === 'POST',
    );
    expect(postCall).toBeDefined();
    const sentBody = JSON.parse(postCall![1].body as string);
    expect(sentBody.provider_id).toBe('home_assistant');
    expect(sentBody.display_label).toBe('Home Assistant');
    expect(sentBody.url_override).toBe('http://homeassistant.local:8123/mcp_server/sse');
    expect(sentBody.secrets).toEqual({ HA_LONG_LIVED_TOKEN: 'ha-long-lived-secret' });

    // Drawer closes cleanly after successful submit
    expect(wrapper.find('input[type="password"]').exists()).toBe(false);
  });
});
