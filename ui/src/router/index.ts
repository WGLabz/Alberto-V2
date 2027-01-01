import { createRouter, createWebHistory } from 'vue-router';
import { useAuthStore } from '@/stores/auth';

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true, title: 'Sign In' },
    },
    {
      path: '/',
      name: 'village',
      component: () => import('@/views/VillageView.vue'),
      meta: { title: 'Alberto HQ' },
    },
    {
      path: '/embed/village',
      name: 'embed-village',
      component: () => import('@/views/VillageView.vue'),
      meta: { title: 'Alberto Village', embed: true },
    },
    {
      path: '/chat',
      name: 'chat',
      redirect: (to) => ({ name: 'village', query: to.query }),
    },
    {
      path: '/marketplace',
      name: 'marketplace',
      component: () => import('@/views/MarketplaceView.vue'),
      meta: { title: 'Marketplace' },
    },
    {
      path: '/approvals',
      name: 'approvals',
      component: () => import('@/views/ApprovalsView.vue'),
      meta: { title: 'Approvals' },
    },
    {
      path: '/attention',
      name: 'attention',
      component: () => import('@/views/AttentionView.vue'),
      meta: { title: 'Attention Hub' },
    },
    {
      path: '/workflows',
      name: 'workflows',
      component: () => import('@/views/WorkflowsView.vue'),
      meta: { title: 'Workflows' },
    },
    {
      path: '/scouts',
      redirect: '/workflows',
    },
    {
      path: '/schedules',
      alias: '/reminders',
      name: 'schedules',
      component: () => import('@/views/SchedulesView.vue'),
      meta: { title: 'Clock & Reminders' },
    },
    {
      path: '/agents',
      alias: '/souls',
      name: 'agents',
      component: () => import('@/views/SoulsView.vue'),
      meta: { title: 'Agents & Souls' },
    },
    {
      path: '/observability',
      name: 'observability',
      component: () => import('@/views/ObservabilityView.vue'),
      meta: { title: 'Observability' },
    },
    {
      path: '/memory',
      name: 'memory',
      component: () => import('@/views/MemoryView.vue'),
      meta: { title: 'Memory Vault' },
    },
    {
      path: '/embed/graph',
      name: 'embed-graph',
      component: () => import('@/views/GraphEmbedView.vue'),
      meta: { title: 'Knowledge Graph', embed: true },
    },
    {
      path: '/map',
      name: 'map',
      component: () => import('@/views/MapView.vue'),
      meta: { title: 'Places & Map' },
    },
    {
      path: '/embed/map',
      name: 'embed-map',
      component: () => import('@/views/MapView.vue'),
      meta: { title: 'Places & Map', embed: true },
    },
    {
      path: '/helpers',
      name: 'helpers',
      component: () => import('@/views/HelpersView.vue'),
      meta: { title: 'Tool Shed' },
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/SettingsView.vue'),
      meta: { title: 'Settings' },
    },
  ],
});

router.beforeEach((to) => {
  const auth = useAuthStore();
  if (!to.meta.public && !auth.isAuthenticated) {
    return { name: 'login' };
  }
  if (to.name === 'login' && auth.isAuthenticated) {
    return { name: 'village' };
  }
  return true;
});

export default router;
