/** Deterministic per-entity-type accent colors for the Memory Vault & Knowledge Graph. */

const TYPE_COLOR_MAP: Record<string, string> = {
  device: '#06b6d4',
  area: '#f59e0b',
  zone: '#eab308',
  place: '#f97316',
  person: '#8b5cf6',
  agent: '#10b981',
  minion: '#14b8a6',
  scout: '#22c55e',
  helper: '#84cc16',
  integration: '#3b82f6',
  integrationdigest: '#0ea5e9',
  automation: '#ec4899',
  event: '#d946ef',
  project: '#6366f1',
  organization: '#a855f7',
  system: '#64748b',
  systemstatus: '#64748b',
  tool: '#0284c7',
  decision: '#f43f5e',
  preference: '#10b981',
  softwareupdate: '#fb7185',
};

const FALLBACK_PALETTE = [
  '#06b6d4',
  '#8b5cf6',
  '#10b981',
  '#f59e0b',
  '#3b82f6',
  '#ec4899',
  '#6366f1',
  '#14b8a6',
  '#f97316',
  '#a855f7',
];

export function entityTypeColor(entityType?: string | null): string {
  const key = (entityType || '').trim().toLowerCase().replace(/[^a-z0-9]/g, '');
  if (!key) return '#64748b';
  if (TYPE_COLOR_MAP[key]) return TYPE_COLOR_MAP[key];
  let hash = 0;
  for (let i = 0; i < key.length; i += 1) {
    hash = (hash * 31 + key.charCodeAt(i)) >>> 0;
  }
  return FALLBACK_PALETTE[hash % FALLBACK_PALETTE.length];
}
