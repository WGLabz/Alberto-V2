import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';

/// Mobile Memory & Markdown inspector with optimistic `if_match_hash` editing (P6-04).
class MemoryScreen extends ConsumerStatefulWidget {
  const MemoryScreen({super.key});

  @override
  ConsumerState<MemoryScreen> createState() => _MemoryScreenState();
}

class _MemoryScreenState extends ConsumerState<MemoryScreen> {
  List<MemoryDocumentSummary> _docs = const [];
  MemoryDocumentDetail? _activeDoc;
  final _editCtrl = TextEditingController();
  bool _editing = false;
  bool _saving = false;
  String? _statusMsg;

  @override
  void initState() {
    super.initState();
    _loadDocs();
  }

  @override
  void dispose() {
    _editCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadDocs() async {
    try {
      final list = await ref.read(apiClientProvider).listMemoryDocuments();
      if (mounted) setState(() => _docs = list);
    } catch (_) {}
  }

  Future<void> _openDoc(MemoryDocumentSummary summary) async {
    try {
      final detail = await ref.read(apiClientProvider).fetchMemoryDocument(summary.relPath);
      if (mounted) {
        setState(() {
          _activeDoc = detail;
          _editCtrl.text = detail.content;
          _editing = false;
          _statusMsg = null;
        });
      }
    } catch (err) {
      if (mounted) setState(() => _statusMsg = err.toString());
    }
  }

  Future<void> _saveDoc() async {
    final doc = _activeDoc;
    if (doc == null) return;
    setState(() {
      _saving = true;
      _statusMsg = null;
    });
    try {
      await ref.read(apiClientProvider).saveMemoryDocument(
            docId: doc.docId,
            content: _editCtrl.text,
            ifMatchHash: doc.contentHash,
          );
      final refreshed = await ref.read(apiClientProvider).fetchMemoryDocument(doc.relPath);
      if (mounted) {
        setState(() {
          _activeDoc = refreshed;
          _editing = false;
          _statusMsg = 'Saved cleanly.';
        });
      }
    } catch (err) {
      if (mounted) setState(() => _statusMsg = 'Save failed (check 409 conflict): $err');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;

    if (_activeDoc != null) {
      return Column(
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3, vertical: 6),
            decoration: BoxDecoration(
              color: c.bgSurface,
              border: Border(bottom: BorderSide(color: c.borderSubtle)),
            ),
            child: Row(
              children: [
                IconButton(
                  icon: const Icon(Icons.arrow_back, size: 18),
                  onPressed: () => setState(() => _activeDoc = null),
                ),
                Expanded(
                  child: Text(
                    _activeDoc!.relPath,
                    style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                TextButton(
                  onPressed: _saving
                      ? null
                      : () {
                          if (_editing) {
                            _saveDoc();
                          } else {
                            setState(() => _editing = true);
                          }
                        },
                  child: Text(_editing ? 'Save' : 'Edit'),
                ),
              ],
            ),
          ),
          if (_statusMsg != null)
            Padding(
              padding: const EdgeInsets.all(AlbertoSpacing.s2),
              child: Text(_statusMsg!, style: TextStyle(fontSize: 12, color: c.textSecondary)),
            ),
          Expanded(
            child: _editing
                ? Padding(
                    padding: const EdgeInsets.all(AlbertoSpacing.s3),
                    child: TextField(
                      controller: _editCtrl,
                      maxLines: null,
                      expands: true,
                      textAlignVertical: TextAlignVertical.top,
                    ),
                  )
                : Markdown(data: _activeDoc!.content, selectable: true),
          ),
        ],
      );
    }

    return RefreshIndicator(
      onRefresh: _loadDocs,
      child: ListView(
        padding: const EdgeInsets.all(AlbertoSpacing.s3),
        children: [
          if (_docs.isEmpty)
            SurfaceCard(
              child: Text(
                'No Markdown memory notes yet.',
                style: TextStyle(fontSize: 13, color: c.textSecondary),
              ),
            ),
          for (final d in _docs) ...[
            SurfaceCard(
              onTap: () => _openDoc(d),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(d.title, style: const TextStyle(fontWeight: FontWeight.w600)),
                        const SizedBox(height: 2),
                        Text(d.relPath, style: TextStyle(fontSize: 11, color: c.textSecondary)),
                      ],
                    ),
                  ),
                  StatusBadge(label: d.scope, tone: BadgeTone.neutral),
                ],
              ),
            ),
            const SizedBox(height: AlbertoSpacing.s2),
          ],
        ],
      ),
    );
  }
}
