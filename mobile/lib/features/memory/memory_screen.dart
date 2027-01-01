import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/models.dart';
import '../../shared/error_mapper.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';
import 'memory_graph_embed_view.dart';

/// Clean mobile Memory explorer: hybrid semantic/graph search, Markdown notes (view & edit),
/// and structured Knowledge Graph entities & facts. Pull down to refresh.
class MemoryScreen extends ConsumerStatefulWidget {
  const MemoryScreen({super.key});

  @override
  ConsumerState<MemoryScreen> createState() => _MemoryScreenState();
}

class _MemoryScreenState extends ConsumerState<MemoryScreen> {
  final _searchCtrl = TextEditingController();
  int _tab = 0; // 0 = Notes, 1 = Facts, 2 = Graph
  bool _autoSelectedTab = false;
  bool _loading = true;
  bool _searching = false;
  String _activeQuery = '';

  List<MemoryDocumentSummary> _docs = const [];
  List<Map<String, dynamic>> _nodes = const [];
  List<Map<String, dynamic>> _edges = const [];
  List<Map<String, dynamic>> _facts = const [];
  Map<String, dynamic>? _searchResult;
  String? _searchError;

  @override
  void initState() {
    super.initState();
    _loadAll();
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadAll() async {
    final api = ref.read(apiClientProvider);
    List<MemoryDocumentSummary> docs = _docs;
    List<Map<String, dynamic>> nodes = _nodes;
    List<Map<String, dynamic>> edges = _edges;
    List<Map<String, dynamic>> facts = _facts;

    await Future.wait([
      api.listMemoryDocuments().then((v) => docs = v).catchError((_) => docs),
      api.fetchMemoryGraph(includeHistorical: false).then((g) {
        final rawNodes = (g['nodes'] as List<dynamic>? ?? const []);
        final rawEdges = (g['edges'] as List<dynamic>? ?? const []);
        final rawFacts = (g['facts'] as List<dynamic>? ?? const []);
        nodes = rawNodes.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
        edges = rawEdges.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
        facts = rawFacts.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
      }).catchError((_) {}),
    ]);

    if (mounted) {
      setState(() {
        _docs = docs;
        _nodes = nodes;
        _edges = edges;
        _facts = facts;
        if (!_autoSelectedTab) {
          _autoSelectedTab = true;
          if (docs.isEmpty && facts.isNotEmpty) {
            _tab = 1;
          } else if (docs.isEmpty && nodes.isNotEmpty) {
            _tab = 2;
          }
        }
        _loading = false;
      });
    }
  }

  Future<void> _runSearch(String raw) async {
    final q = raw.trim();
    if (q.isEmpty) {
      setState(() {
        _activeQuery = '';
        _searchResult = null;
        _searchError = null;
        _searching = false;
      });
      return;
    }
    setState(() {
      _activeQuery = q;
      _searching = true;
      _searchError = null;
    });
    try {
      final res = await ref.read(apiClientProvider).searchMemory(q);
      if (mounted && _activeQuery == q) {
        setState(() {
          _searchResult = res;
          _searching = false;
        });
      }
    } catch (err) {
      if (mounted && _activeQuery == q) {
        setState(() {
          _searchError = mapApiError(err);
          _searching = false;
        });
      }
    }
  }

  Future<void> _openDocumentSheet(MemoryDocumentSummary summary) async {
    final c = context.albertoColors;
    final theme = Theme.of(context);
    MemoryDocumentDetail? detail;
    String? loadErr;
    var loading = true;
    var editing = false;
    var saving = false;
    final bodyCtrl = TextEditingController();

    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => StatefulBuilder(
        builder: (sheetCtx, setSheetState) {
          if (loading) {
            loading = false;
            ref.read(apiClientProvider).fetchMemoryDocument(summary.relPath).then((d) {
              bodyCtrl.text = d.content;
              if (sheetCtx.mounted) setSheetState(() => detail = d);
            }).catchError((Object err) {
              if (sheetCtx.mounted) setSheetState(() => loadErr = mapApiError(err));
            });
          }

          return Padding(
            padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(sheetCtx).bottom),
            child: SafeArea(
              child: ConstrainedBox(
                constraints: BoxConstraints(
                  maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.84,
                ),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AlbertoSpacing.s4,
                    0,
                    AlbertoSpacing.s4,
                    AlbertoSpacing.s4,
                  ),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  detail?.title.isNotEmpty == true ? detail!.title : summary.title,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(
                                    fontSize: 15,
                                    fontWeight: FontWeight.w600,
                                    color: c.textPrimary,
                                  ),
                                ),
                                Text(
                                  summary.relPath,
                                  overflow: TextOverflow.ellipsis,
                                  style: AlbertoTypography.mono(
                                    fontSize: 11,
                                    color: c.textSecondary,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          if (detail != null && !editing)
                            TextButton.icon(
                              onPressed: () => setSheetState(() => editing = true),
                              icon: const Icon(Icons.edit_outlined, size: 15),
                              label: const Text('Edit'),
                            )
                          else if (detail != null && editing) ...[
                            TextButton(
                              onPressed: saving
                                  ? null
                                  : () {
                                      bodyCtrl.text = detail!.content;
                                      setSheetState(() => editing = false);
                                    },
                              child: const Text('Cancel'),
                            ),
                            FilledButton(
                              onPressed: saving
                                  ? null
                                  : () async {
                                      setSheetState(() => saving = true);
                                      try {
                                        final saved =
                                            await ref.read(apiClientProvider).saveMemoryDocument(
                                                  docId: detail!.docId,
                                                  relPath: detail!.relPath,
                                                  title: detail!.title,
                                                  scope: detail!.scope,
                                                  ownerId: detail!.ownerId,
                                                  body: bodyCtrl.text,
                                                  tags: detail!.tags,
                                                  ifMatchHash: detail!.contentHash,
                                                );
                                        final newHash =
                                            (saved['content_hash'] ?? detail!.contentHash)
                                                .toString();
                                        detail = MemoryDocumentDetail(
                                          docId: detail!.docId,
                                          relPath: detail!.relPath,
                                          title: detail!.title,
                                          scope: detail!.scope,
                                          ownerId: detail!.ownerId,
                                          content: bodyCtrl.text,
                                          tags: detail!.tags,
                                          contentHash: newHash,
                                        );
                                        if (sheetCtx.mounted) {
                                          setSheetState(() {
                                            saving = false;
                                            editing = false;
                                          });
                                        }
                                        await _loadAll();
                                      } catch (err) {
                                        if (sheetCtx.mounted) {
                                          setSheetState(() => saving = false);
                                          ScaffoldMessenger.of(sheetCtx).showSnackBar(
                                            SnackBar(content: Text(mapApiError(err))),
                                          );
                                        }
                                      }
                                    },
                              child: Text(saving ? 'Saving…' : 'Save'),
                            ),
                          ],
                        ],
                      ),
                      const SizedBox(height: 8),
                      Divider(height: 1, color: c.borderSubtle),
                      const SizedBox(height: 8),
                      if (loadErr != null)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 20),
                          child: Text(loadErr!, style: TextStyle(fontSize: 12.5, color: c.statusDanger)),
                        )
                      else if (detail == null)
                        const Padding(
                          padding: EdgeInsets.symmetric(vertical: 32),
                          child: Center(
                            child: SizedBox(
                              width: 20,
                              height: 20,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            ),
                          ),
                        )
                      else if (editing)
                        Flexible(
                          child: TextField(
                            controller: bodyCtrl,
                            maxLines: null,
                            expands: false,
                            minLines: 10,
                            style: AlbertoTypography.mono(fontSize: 12.5, height: 1.45),
                            decoration: const InputDecoration(
                              hintText: 'Markdown content…',
                              alignLabelWithHint: true,
                            ),
                          ),
                        )
                      else
                        Flexible(
                          child: SingleChildScrollView(
                            child: MarkdownBody(
                              data: detail!.content.isNotEmpty
                                  ? detail!.content
                                  : '_Empty memory note._',
                              selectable: true,
                              styleSheet: MarkdownStyleSheet.fromTheme(theme).copyWith(
                                p: TextStyle(fontSize: 13.5, height: 1.48, color: c.textPrimary),
                                h1: TextStyle(
                                  fontSize: 17,
                                  fontWeight: FontWeight.w700,
                                  color: c.textPrimary,
                                ),
                                h2: TextStyle(
                                  fontSize: 15,
                                  fontWeight: FontWeight.w600,
                                  color: c.textPrimary,
                                ),
                                code: AlbertoTypography.mono(fontSize: 12, color: c.textPrimary)
                                    .copyWith(backgroundColor: c.bgElevated),
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
    bodyCtrl.dispose();
  }

  String _slugifyTitle(String title) {
    final cleaned = title
        .toLowerCase()
        .replaceAll(RegExp(r'[^a-z0-9]+'), '-')
        .replaceAll(RegExp(r'^-+|-+$'), '');
    return cleaned.isNotEmpty ? cleaned : 'note-${DateTime.now().millisecondsSinceEpoch}';
  }

  Future<void> _showCreateNoteSheet() async {
    final c = context.albertoColors;
    final currentUser = ref.read(sessionProvider).currentUser;
    final isChild = currentUser?.isChild == true;
    final titleCtrl = TextEditingController();
    final bodyCtrl = TextEditingController();
    var scope = isChild ? 'user' : 'global';
    var saving = false;

    final created = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => StatefulBuilder(
        builder: (sheetCtx, setSheetState) => Padding(
          padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(sheetCtx).bottom),
          child: SafeArea(
            child: SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(
                AlbertoSpacing.s4,
                0,
                AlbertoSpacing.s4,
                AlbertoSpacing.s4,
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'New Memory Note',
                          style: TextStyle(
                            fontSize: 15,
                            fontWeight: FontWeight.w600,
                            color: c.textPrimary,
                          ),
                        ),
                      ),
                      FilledButton(
                        onPressed: saving
                            ? null
                            : () async {
                                final title = titleCtrl.text.trim();
                                final body = bodyCtrl.text.trim();
                                if (title.isEmpty) return;
                                setSheetState(() => saving = true);
                                try {
                                  final ownerId = scope == 'user'
                                      ? (currentUser?.id ?? 'usr_primary')
                                      : 'system';
                                  final folder = scope == 'user' ? 'personal' : 'household';
                                  final slug = _slugifyTitle(title);
                                  final docId = 'doc_${DateTime.now().millisecondsSinceEpoch}';
                                  await ref.read(apiClientProvider).saveMemoryDocument(
                                        docId: docId,
                                        relPath: '$folder/$slug.md',
                                        title: title,
                                        scope: scope,
                                        ownerId: ownerId,
                                        body: body.isNotEmpty ? body : '# $title\n',
                                      );
                                  if (sheetCtx.mounted) Navigator.of(sheetCtx).pop(true);
                                } catch (err) {
                                  if (sheetCtx.mounted) {
                                    setSheetState(() => saving = false);
                                    ScaffoldMessenger.of(sheetCtx).showSnackBar(
                                      SnackBar(content: Text(mapApiError(err))),
                                    );
                                  }
                                }
                              },
                        child: Text(saving ? 'Saving…' : 'Create'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: titleCtrl,
                    textCapitalization: TextCapitalization.sentences,
                    decoration: const InputDecoration(
                      labelText: 'Title',
                      hintText: 'e.g. Wi-Fi & Router Notes',
                    ),
                  ),
                  if (!isChild) ...[
                    const SizedBox(height: 10),
                    AlbertoSegmentedControl<String>(
                      value: scope,
                      onChanged: (v) => setSheetState(() => scope = v),
                      options: const [
                        SegmentOption(
                          value: 'global',
                          label: 'Household',
                          icon: Icons.home_outlined,
                        ),
                        SegmentOption(
                          value: 'user',
                          label: 'Personal',
                          icon: Icons.person_outline,
                        ),
                      ],
                    ),
                  ],
                  const SizedBox(height: 10),
                  TextField(
                    controller: bodyCtrl,
                    minLines: 6,
                    maxLines: 12,
                    style: AlbertoTypography.mono(fontSize: 12.5, height: 1.45),
                    decoration: const InputDecoration(
                      labelText: 'Notes (Markdown)',
                      alignLabelWithHint: true,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
    titleCtrl.dispose();
    bodyCtrl.dispose();
    if (created == true) {
      await _loadAll();
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;

    return Container(
      color: c.bgCanvas,
      child: Column(
        children: [
          Container(
            height: 44,
            padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3),
            decoration: BoxDecoration(
              color: c.bgSurface,
              border: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
            ),
            child: Row(
              children: [
                Icon(Icons.auto_stories_outlined, size: 16, color: c.accentPrimary),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    'Memory',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -0.2,
                      color: c.textPrimary,
                    ),
                  ),
                ),
                IconButton(
                  tooltip: 'New note',
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                  icon: Icon(Icons.add_rounded, size: 20, color: c.accentPrimary),
                  onPressed: _showCreateNoteSheet,
                ),
              ],
            ),
          ),
          Container(
            padding: const EdgeInsets.fromLTRB(
              AlbertoSpacing.s3,
              AlbertoSpacing.s2,
              AlbertoSpacing.s3,
              AlbertoSpacing.s2,
            ),
            decoration: BoxDecoration(
              color: c.bgSurface,
              border: Border(bottom: BorderSide(color: c.borderSubtle)),
            ),
            child: Column(
              children: [
                TextField(
                  controller: _searchCtrl,
                  textInputAction: TextInputAction.search,
                  style: TextStyle(fontSize: 13.5, color: c.textPrimary),
                  decoration: InputDecoration(
                    hintText: 'Search memories, facts, notes…',
                    prefixIcon: Icon(Icons.search_rounded, size: 18, color: c.textSecondary),
                    prefixIconConstraints: const BoxConstraints(minWidth: 36, minHeight: 34),
                    suffixIcon: _searchCtrl.text.isNotEmpty || _activeQuery.isNotEmpty
                        ? IconButton(
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                            icon: Icon(Icons.close_rounded, size: 16, color: c.textSecondary),
                            onPressed: () {
                              _searchCtrl.clear();
                              _runSearch('');
                            },
                          )
                        : null,
                    contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                  ),
                  onChanged: (_) => setState(() {}),
                  onSubmitted: _runSearch,
                ),
                if (_activeQuery.isEmpty) ...[
                  const SizedBox(height: AlbertoSpacing.s2),
                  AlbertoSegmentedControl<int>(
                    value: _tab,
                    onChanged: (v) => setState(() => _tab = v),
                    options: [
                      SegmentOption(
                        value: 0,
                        label: 'Notes',
                        icon: Icons.description_outlined,
                        count: _docs.length,
                      ),
                      SegmentOption(
                        value: 1,
                        label: 'Facts',
                        icon: Icons.fact_check_outlined,
                        count: _facts.isNotEmpty
                            ? _facts.length
                            : (_edges.isNotEmpty ? _edges.length : _nodes.length),
                      ),
                      const SegmentOption(
                        value: 2,
                        label: 'Graph',
                        icon: Icons.hub_outlined,
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
          Expanded(
            child: _tab == 2
                ? _buildGraphView(c)
                : _activeQuery.isNotEmpty
                    ? _buildSearchResults(c)
                    : RefreshIndicator(
                        onRefresh: _loadAll,
                        child: _tab == 0 ? _buildNotesList(c) : _buildFactsList(c),
                      ),
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState({
    required IconData icon,
    required String title,
    required String subtitle,
    required AlbertoColors c,
  }) {
    return LayoutBuilder(
      builder: (context, constraints) => SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        child: ConstrainedBox(
          constraints: BoxConstraints(minHeight: constraints.maxHeight),
          child: Center(
            child: Padding(
              padding: const EdgeInsets.all(AlbertoSpacing.s6),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: 46,
                    height: 46,
                    decoration: BoxDecoration(
                      color: c.accentPrimary.withValues(alpha: 0.14),
                      shape: BoxShape.circle,
                      border: Border.all(color: c.accentPrimary.withValues(alpha: 0.35)),
                    ),
                    child: Icon(icon, size: 21, color: c.accentPrimary),
                  ),
                  const SizedBox(height: AlbertoSpacing.s3),
                  Text(
                    title,
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: c.textPrimary,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    subtitle,
                    textAlign: TextAlign.center,
                    style: TextStyle(fontSize: 12.5, height: 1.4, color: c.textSecondary),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildSearchResults(AlbertoColors c) {
    if (_searching) {
      return const Center(
        child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2)),
      );
    }
    if (_searchError != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(_searchError!, textAlign: TextAlign.center, style: TextStyle(color: c.statusDanger)),
        ),
      );
    }
    final res = _searchResult ?? const {};
    final facts = (res['facts'] as List<dynamic>? ?? const [])
        .whereType<Map>()
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
    final chunks = (res['chunks'] as List<dynamic>? ??
            res['documents'] as List<dynamic>? ??
            res['narrative'] as List<dynamic>? ??
            const [])
        .whereType<Map>()
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
    final rendered = (res['rendered_context'] ?? res['summary'] ?? '').toString().trim();

    if (facts.isEmpty && chunks.isEmpty && rendered.isEmpty) {
      return _buildEmptyState(
        icon: Icons.search_off_rounded,
        title: 'No matches',
        subtitle: 'No memories matched “$_activeQuery”.',
        c: c,
      );
    }

    return ListView(
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      children: [
        if (facts.isNotEmpty) ...[
          Padding(
            padding: const EdgeInsets.only(left: 2, bottom: 6),
            child: Text(
              'MATCHING FACTS (${facts.length})',
              style: TextStyle(
                fontSize: 11,
                fontWeight: FontWeight.w600,
                letterSpacing: 0.7,
                color: c.textSecondary,
              ),
            ),
          ),
          for (final f in facts) ...[
            SurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    (f['statement'] ?? f['text'] ?? '').toString(),
                    style: TextStyle(fontSize: 13, height: 1.4, color: c.textPrimary),
                  ),
                  if ((f['predicate'] ?? '').toString().isNotEmpty) ...[
                    const SizedBox(height: 6),
                    StatusBadge(label: f['predicate'].toString(), tone: BadgeTone.neutral),
                  ],
                ],
              ),
            ),
            const SizedBox(height: AlbertoSpacing.s2),
          ],
        ],
        if (chunks.isNotEmpty) ...[
          Padding(
            padding: const EdgeInsets.only(left: 2, top: 6, bottom: 6),
            child: Text(
              'MATCHING NOTES (${chunks.length})',
              style: TextStyle(
                fontSize: 11,
                fontWeight: FontWeight.w600,
                letterSpacing: 0.7,
                color: c.textSecondary,
              ),
            ),
          ),
          for (final ch in chunks) ...[
            SurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if ((ch['title'] ?? ch['rel_path'] ?? ch['source'] ?? '').toString().isNotEmpty)
                    Text(
                      (ch['title'] ?? ch['rel_path'] ?? ch['source']).toString(),
                      style: TextStyle(
                        fontSize: 12.5,
                        fontWeight: FontWeight.w600,
                        color: c.accentPrimary,
                      ),
                    ),
                  const SizedBox(height: 4),
                  Text(
                    (ch['text'] ?? ch['snippet'] ?? ch['content'] ?? '').toString(),
                    maxLines: 5,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 12.5, height: 1.4, color: c.textPrimary),
                  ),
                ],
              ),
            ),
            const SizedBox(height: AlbertoSpacing.s2),
          ],
        ],
        if (facts.isEmpty && chunks.isEmpty && rendered.isNotEmpty)
          SurfaceCard(
            child: SelectableText(
              rendered,
              style: TextStyle(fontSize: 13, height: 1.45, color: c.textPrimary),
            ),
          ),
      ],
    );
  }

  Widget _buildNotesList(AlbertoColors c) {
    if (_loading && _docs.isEmpty) {
      return const Center(
        child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2)),
      );
    }
    if (_docs.isEmpty) {
      return _buildEmptyState(
        icon: Icons.description_outlined,
        title: 'No memory notes yet',
        subtitle: 'Household and personal Markdown notes saved by Alberto will appear here.',
        c: c,
      );
    }
    return ListView.separated(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      itemCount: _docs.length,
      separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s2),
      itemBuilder: (_, idx) {
        final doc = _docs[idx];
        return SurfaceCard(
          padding: EdgeInsets.zero,
          child: InkWell(
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
            onTap: () => _openDocumentSheet(doc),
            child: Padding(
              padding: const EdgeInsets.all(AlbertoSpacing.s3),
              child: Row(
                children: [
                  Container(
                    width: 30,
                    height: 30,
                    decoration: BoxDecoration(
                      color: c.accentPrimary.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                    ),
                    child: Icon(Icons.description_outlined, size: 16, color: c.accentPrimary),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          doc.title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          doc.relPath,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AlbertoTypography.mono(fontSize: 11, color: c.textSecondary),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  StatusBadge(label: doc.scope, tone: BadgeTone.neutral),
                  const SizedBox(width: 2),
                  Icon(Icons.chevron_right_rounded, size: 18, color: c.textSecondary),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildGraphView(AlbertoColors c) {
    if (_loading && _nodes.isEmpty) {
      return const Center(
        child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2)),
      );
    }
    if (_nodes.isEmpty) {
      return _buildEmptyState(
        icon: Icons.hub_outlined,
        title: 'No graph entities yet',
        subtitle: 'Entities and relationships extracted from your conversations will appear here.',
        c: c,
      );
    }
    return EmbeddedMemoryGraphView(
      nodes: _nodes,
      edges: _edges,
      facts: _facts,
      filterQuery: _activeQuery,
      onRefresh: _loadAll,
    );
  }

  Widget _buildFactsList(AlbertoColors c) {
    if (_loading && _facts.isEmpty && _nodes.isEmpty && _edges.isEmpty) {
      return const Center(
        child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2)),
      );
    }
    if (_facts.isEmpty && _edges.isEmpty && _nodes.isEmpty) {
      return _buildEmptyState(
        icon: Icons.hub_outlined,
        title: 'No structured facts yet',
        subtitle: 'As you chat with Alberto, extracted household entities and facts appear here.',
        c: c,
      );
    }

    final nodeNames = <String, String>{
      for (final n in _nodes)
        (n['id'] ?? '').toString(): (n['name'] ?? n['label'] ?? n['id'] ?? '').toString(),
    };

    final rows = _facts.isNotEmpty ? _facts : _edges;
    if (rows.isNotEmpty) {
      return ListView.separated(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(AlbertoSpacing.s3),
        itemCount: rows.length,
        separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s2),
        itemBuilder: (_, idx) {
          final e = rows[idx];
          final subj = nodeNames[(e['subject_id'] ?? e['source'] ?? '').toString()] ??
              (e['subject_id'] ?? e['source'] ?? '').toString();
          final obj = nodeNames[(e['object_id'] ?? e['target'] ?? '').toString()] ??
              (e['object_id'] ?? e['target'] ?? '').toString();
          final pred = (e['predicate'] ?? e['label'] ?? '').toString();
          final stmt = (e['statement'] ?? '').toString().trim();
          final headline = obj.isNotEmpty && subj.isNotEmpty
              ? '$subj → $obj'
              : (subj.isNotEmpty ? subj : (obj.isNotEmpty ? obj : 'Fact'));
          return SurfaceCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        headline,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13),
                      ),
                    ),
                    if (pred.isNotEmpty) ...[
                      const SizedBox(width: 8),
                      StatusBadge(label: pred, tone: BadgeTone.neutral),
                    ],
                  ],
                ),
                if (stmt.isNotEmpty) ...[
                  const SizedBox(height: 5),
                  Text(
                    stmt,
                    style: TextStyle(fontSize: 12.5, height: 1.4, color: c.textSecondary),
                  ),
                ],
              ],
            ),
          );
        },
      );
    }

    return ListView.separated(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      itemCount: _nodes.length,
      separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s2),
      itemBuilder: (_, idx) {
        final n = _nodes[idx];
        final name = (n['name'] ?? n['label'] ?? n['id'] ?? '').toString();
        final type = (n['entity_type'] ?? n['type'] ?? '').toString();
        return SurfaceCard(
          child: Row(
            children: [
              Expanded(
                child: Text(
                  name,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                ),
              ),
              if (type.isNotEmpty) StatusBadge(label: type, tone: BadgeTone.neutral),
            ],
          ),
        );
      },
    );
  }
}
