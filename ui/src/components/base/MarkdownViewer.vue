<script setup lang="ts">
import { computed } from 'vue';
import { useRouter } from 'vue-router';
import DOMPurify from 'dompurify';
import { marked } from 'marked';

const router = useRouter();

const props = withDefaults(
  defineProps<{
    content: string;
    editable?: boolean;
    ifMatchHash?: string;
    conflictBanner?: boolean;
  }>(),
  {
    editable: false,
    conflictBanner: false,
  },
);

const emit = defineEmits<{
  (e: 'update:content', value: string): void;
  (e: 'reload-disk'): void;
}>();

const sanitizedHtml = computed(() => {
  const raw = marked.parse(props.content || '', { async: false });
  return DOMPurify.sanitize(typeof raw === 'string' ? raw : '');
});

function handleLinkClick(event: MouseEvent): void {
  const anchor = (event.target as HTMLElement | null)?.closest('a');
  if (!anchor) return;
  const href = anchor.getAttribute('href') || '';
  if (href.startsWith('/') && !href.startsWith('//')) {
    event.preventDefault();
    void router.push(href);
  }
}
</script>

<template>
  <div class="md-wrap">
    <div v-if="conflictBanner" class="conflict-bar row-between">
      <span>Markdown file changed on disk while you were editing.</span>
      <button class="reload-btn" type="button" @click="emit('reload-disk')">Reload Disk Version</button>
    </div>
    <textarea
      v-if="editable"
      class="md-editor mono"
      :value="content"
      @input="emit('update:content', ($event.target as HTMLTextAreaElement).value)"
    />
    <!-- eslint-disable-next-line vue/no-v-html -->
    <div v-else class="md-rendered" @click="handleLinkClick" v-html="sanitizedHtml" />
  </div>
</template>

<style scoped>
.md-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.conflict-bar {
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--status-approval);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  color: var(--status-approval);
  font-size: var(--text-xs);
}
.reload-btn {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: var(--space-1) var(--space-2);
  cursor: pointer;
  color: var(--text-primary);
}
.md-editor {
  width: 100%;
  min-height: 260px;
  padding: var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-sm);
  resize: vertical;
}
.md-rendered {
  font-size: var(--text-sm);
  line-height: 1.55;
  word-break: break-word;
}
.md-rendered :deep(> :first-child) {
  margin-top: 0;
}
.md-rendered :deep(> :last-child) {
  margin-bottom: 0;
}
.md-rendered :deep(p + p),
.md-rendered :deep(p + ul),
.md-rendered :deep(p + ol),
.md-rendered :deep(ul + p),
.md-rendered :deep(ol + p),
.md-rendered :deep(pre + p),
.md-rendered :deep(blockquote + p),
.md-rendered :deep(table + p) {
  margin-top: 0.6em;
}
.md-rendered :deep(h1),
.md-rendered :deep(h2),
.md-rendered :deep(h3),
.md-rendered :deep(h4) {
  font-weight: 600;
  line-height: 1.3;
  letter-spacing: -0.01em;
  margin: 0.85em 0 0.35em;
}
.md-rendered :deep(h1) { font-size: 1.15em; }
.md-rendered :deep(h2) { font-size: 1.08em; }
.md-rendered :deep(h3),
.md-rendered :deep(h4) { font-size: 1em; }
.md-rendered :deep(ul),
.md-rendered :deep(ol) {
  margin: 0.45em 0;
  padding-left: 1.35em;
}
.md-rendered :deep(li + li) {
  margin-top: 0.2em;
}
.md-rendered :deep(blockquote) {
  margin: 0.5em 0;
  padding: 4px 10px;
  border-left: 2px solid var(--border-strong);
  color: var(--text-secondary);
}
.md-rendered :deep(hr) {
  border: none;
  border-top: 1px solid var(--border-subtle);
  margin: 0.75em 0;
}
.md-rendered :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: 0.5em 0;
  font-size: var(--text-xs);
}
.md-rendered :deep(th),
.md-rendered :deep(td) {
  padding: 5px 8px;
  border: 1px solid var(--border-subtle);
  text-align: left;
}
.md-rendered :deep(th) {
  background: var(--bg-elevated);
  font-weight: 600;
}
.md-rendered :deep(pre) {
  margin: 0.5em 0;
  padding: var(--space-2);
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  overflow-x: auto;
}
.md-rendered :deep(code) {
  font-family: var(--font-mono);
  font-size: var(--text-xs);
}
.md-rendered :deep(:not(pre) > code) {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
</style>
