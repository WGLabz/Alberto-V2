/**
 * Embed view options, driven by URL query params (used by the mobile WebView).
 *
 *   /embed/village?hide=chat,minimap,camera
 *   /embed/village?ui=minimal            (hides every optional control)
 *
 * Parts: badge (HQ title), legend (status counts), controls (sound/pause/reset/3D toggle),
 *        camera (preset bar), minimap (radar), toolshed (Tool Shed link), chat (chat pane).
 */
export const EMBED_PARTS = ['badge', 'legend', 'controls', 'camera', 'minimap', 'toolshed', 'chat'] as const;
export type EmbedPart = (typeof EMBED_PARTS)[number];

export function embedHiddenParts(search: string = window.location.search, path: string = window.location.pathname): EmbedPart[] {
  if (!path.startsWith('/embed/')) return [];
  const params = new URLSearchParams(search);
  if (params.get('ui') === 'minimal') return [...EMBED_PARTS];
  const wanted = (params.get('hide') ?? '').split(',').map((s) => s.trim());
  return EMBED_PARTS.filter((p) => wanted.includes(p));
}
