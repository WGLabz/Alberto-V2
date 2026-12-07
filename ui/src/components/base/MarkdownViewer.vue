<script setup lang="ts">
import { computed } from 'vue';
import DOMPurify from 'dompurify';
import { marked } from 'marked';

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
    <div v-else class="md-rendered" v-html="sanitizedHtml" />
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
}
.md-rendered :deep(pre) {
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
</style>
