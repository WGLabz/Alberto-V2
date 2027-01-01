import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../../api/models.dart';
import '../../shared/error_mapper.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';
import '../chat/chat_controller.dart';

final attentionUnreadCountProvider = StateProvider<int>((ref) => 0);

/// Full-page Attention Hub screen displaying Scout briefings & system alerts.
class AttentionScreen extends ConsumerStatefulWidget {
  const AttentionScreen({super.key});

  @override
  ConsumerState<AttentionScreen> createState() => _AttentionScreenState();
}

class _AttentionScreenState extends ConsumerState<AttentionScreen> {
  String _tab = 'unread'; // unread | all | archived
  bool _loading = true;
  String? _error;
  List<AttentionItem> _items = const [];
  final Set<String> _expandedGroups = {};

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = await ref.read(apiClientProvider).listAttention(status: _tab, limit: 80);
      if (!mounted) return;
      ref.read(attentionUnreadCountProvider.notifier).state = res.unreadCount;
      ref.read(sessionProvider.notifier).setUnreadAttentionCount(res.unreadCount);
      setState(() {
        _items = res.items;
        _loading = false;
      });
    } catch (err) {
      if (!mounted) return;
      setState(() {
        _error = mapApiError(err);
        _loading = false;
      });
    }
  }

  Future<void> _markAllRead() async {
    try {
      await ref.read(apiClientProvider).markAllAttentionRead();
      ref.read(attentionUnreadCountProvider.notifier).state = 0;
      ref.read(sessionProvider.notifier).setUnreadAttentionCount(0);
      await _load();
    } catch (err) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(mapApiError(err))));
    }
  }

  Future<void> _openDetail(AttentionItem item) async {
    if (item.isUnread) {
      try {
        await ref.read(apiClientProvider).markAttentionRead(item.id);
        final cur = ref.read(attentionUnreadCountProvider);
        final next = (cur - 1).clamp(0, 9999);
        ref.read(attentionUnreadCountProvider.notifier).state = next;
        ref.read(sessionProvider.notifier).setUnreadAttentionCount(next);
      } catch (_) {}
    }
    if (!mounted) return;
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => AttentionDetailScreen(item: item),
      ),
    );
    if (mounted) {
      unawaited(_load());
    }
  }

  Color _severityColor(AlbertoColors c, String severity) {
    return switch (severity) {
      'urgent' => c.statusDanger,
      'warning' => c.statusApproval,
      _ => c.accentPrimary,
    };
  }

  String _shortTime(String iso) {
    if (iso.length < 16) return iso;
    return '${iso.substring(5, 10)} ${iso.substring(11, 16)}';
  }

  Widget _buildSingleCard(AlbertoColors c, AttentionItem item) {
    final sevColor = _severityColor(c, item.severity);
    return InkWell(
      borderRadius: BorderRadius.circular(10),
      onTap: () => _openDetail(item),
      child: Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: c.bgSurface,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(
            color: item.isUnread ? sevColor.withValues(alpha: 0.55) : c.borderSubtle,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                    color: sevColor.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: Text(
                    item.severity.toUpperCase(),
                    style: TextStyle(
                      fontSize: 10,
                      fontWeight: FontWeight.w700,
                      color: sevColor,
                    ),
                  ),
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    item.sourceName,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 11, color: c.textSecondary),
                  ),
                ),
                if (item.pinned)
                  Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: Icon(Icons.push_pin_rounded, size: 13, color: c.accentPrimary),
                  ),
                Text(
                  _shortTime(item.createdAt),
                  style: TextStyle(fontSize: 10, color: c.textSecondary),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Text(
              item.title,
              style: TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.w600,
                color: c.textPrimary,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              item.summary,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 12, color: c.textSecondary, height: 1.35),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildGroupedList(AlbertoColors c) {
    final groups = <({String key, List<AttentionItem> items})>[];
    final byKey = <String, List<AttentionItem>>{};
    for (final item in _items) {
      final canGroup = !item.pinned && item.summary.trim().isNotEmpty;
      final key = canGroup
          ? '${item.severity}|${item.sourceName}|${item.summary.trim().toLowerCase()}'
          : 'single:${item.id}';
      final existing = byKey[key];
      if (existing != null) {
        existing.add(item);
      } else {
        final list = [item];
        byKey[key] = list;
        groups.add((key: key, items: list));
      }
    }

    return ListView.separated(
      padding: const EdgeInsets.fromLTRB(14, 4, 14, 24),
      itemCount: groups.length,
      separatorBuilder: (_, __) => const SizedBox(height: 8),
      itemBuilder: (_, idx) {
        final group = groups[idx];
        if (group.items.length == 1) {
          return _buildSingleCard(c, group.items.first);
        }
        final expanded = _expandedGroups.contains(group.key);
        final first = group.items.first;
        final sevColor = _severityColor(c, first.severity);
        final unreadInGroup = group.items.where((i) => i.isUnread).length;
        return Container(
          decoration: BoxDecoration(
            color: c.bgSurface,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(
              color: unreadInGroup > 0 ? sevColor.withValues(alpha: 0.55) : c.borderSubtle,
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              InkWell(
                borderRadius: BorderRadius.circular(10),
                onTap: () => setState(() {
                  if (expanded) {
                    _expandedGroups.remove(group.key);
                  } else {
                    _expandedGroups.add(group.key);
                  }
                }),
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                            decoration: BoxDecoration(
                              color: sevColor.withValues(alpha: 0.14),
                              borderRadius: BorderRadius.circular(4),
                            ),
                            child: Text(
                              '${first.severity.toUpperCase()} · ${group.items.length}',
                              style: TextStyle(
                                fontSize: 10,
                                fontWeight: FontWeight.w700,
                                color: sevColor,
                              ),
                            ),
                          ),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              first.sourceName,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(fontSize: 11, color: c.textSecondary),
                            ),
                          ),
                          Text(
                            _shortTime(first.createdAt),
                            style: TextStyle(fontSize: 10, color: c.textSecondary),
                          ),
                          const SizedBox(width: 4),
                          Icon(
                            expanded ? Icons.expand_less_rounded : Icons.expand_more_rounded,
                            size: 17,
                            color: c.textSecondary,
                          ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      Text(
                        '${group.items.length} similar alerts · ${first.summary}',
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                          color: c.textPrimary,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              if (expanded) ...[
                Divider(height: 1, color: c.borderSubtle),
                for (var i = 0; i < group.items.length; i++) ...[
                  if (i > 0) Divider(height: 1, color: c.borderSubtle),
                  InkWell(
                    onTap: () => _openDetail(group.items[i]),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                      child: Row(
                        children: [
                          Expanded(
                            child: Text(
                              group.items[i].title,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 12.5,
                                fontWeight:
                                    group.items[i].isUnread ? FontWeight.w600 : FontWeight.w500,
                                color: c.textPrimary,
                              ),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Text(
                            _shortTime(group.items[i].createdAt),
                            style: TextStyle(fontSize: 10, color: c.textSecondary),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ],
            ],
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final unread = ref.watch(attentionUnreadCountProvider);

    return Scaffold(
      backgroundColor: c.bgCanvas,
      body: Column(
        children: [
          Container(
            height: 44,
            padding: const EdgeInsets.symmetric(horizontal: 14),
            decoration: BoxDecoration(
              color: c.bgSurface,
              border: Border(bottom: BorderSide(color: c.borderSubtle)),
            ),
            child: Row(
              children: [
                Icon(Icons.notifications_active_outlined, size: 18, color: c.accentPrimary),
                const SizedBox(width: 8),
                Text(
                  'Attention Hub',
                  style: TextStyle(
                    fontSize: 15,
                    fontWeight: FontWeight.w600,
                    color: c.textPrimary,
                  ),
                ),
                const Spacer(),
                if (unread > 0)
                  TextButton.icon(
                    onPressed: _markAllRead,
                    icon: const Icon(Icons.done_all_rounded, size: 15),
                    label: const Text('Read all', style: TextStyle(fontSize: 12)),
                  ),
                IconButton(
                  tooltip: 'Timers & Reminders',
                  icon: Icon(Icons.alarm_outlined, size: 19, color: c.textSecondary),
                  onPressed: () => context.push('/reminders'),
                ),
                IconButton(
                  tooltip: 'Refresh',
                  icon: Icon(Icons.refresh_rounded, size: 18, color: c.textSecondary),
                  onPressed: _load,
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 10, 14, 8),
            child: AlbertoSegmentedControl<String>(
              value: _tab,
              onChanged: (v) {
                setState(() => _tab = v);
                unawaited(_load());
              },
              options: [
                SegmentOption(
                  value: 'unread',
                  label: 'Unread',
                  count: unread > 0 ? unread : null,
                  icon: Icons.mark_email_unread_outlined,
                ),
                const SegmentOption(
                  value: 'all',
                  label: 'All',
                  icon: Icons.inbox_outlined,
                ),
                const SegmentOption(
                  value: 'archived',
                  label: 'Archived',
                  icon: Icons.archive_outlined,
                ),
              ],
            ),
          ),
          Expanded(
            child: _loading && _items.isEmpty
                ? const Center(child: CircularProgressIndicator())
                : _error != null && _items.isEmpty
                    ? Center(
                        child: Padding(
                          padding: const EdgeInsets.all(24),
                          child: Text(_error!, style: TextStyle(color: c.statusDanger)),
                        ),
                      )
                    : _items.isEmpty
                        ? Center(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(
                                  Icons.notifications_none_rounded,
                                  size: 36,
                                  color: c.textSecondary,
                                ),
                                const SizedBox(height: 8),
                                Text(
                                  _tab == 'unread' ? 'All caught up' : 'No briefings yet',
                                  style: TextStyle(
                                    fontSize: 15,
                                    fontWeight: FontWeight.w600,
                                    color: c.textPrimary,
                                  ),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  'Scout briefings & alerts will appear here.',
                                  style: TextStyle(fontSize: 12, color: c.textSecondary),
                                ),
                              ],
                            ),
                          )
                        : RefreshIndicator(
                            onRefresh: _load,
                            child: _buildGroupedList(c),
                          ),
          ),
        ],
      ),
    );
  }
}

/// Full-page Briefing Detail screen rendering sanitized `details_html` from briefing-minion.
class AttentionDetailScreen extends ConsumerStatefulWidget {
  const AttentionDetailScreen({super.key, required this.item});

  final AttentionItem item;

  @override
  ConsumerState<AttentionDetailScreen> createState() => _AttentionDetailScreenState();
}

class _AttentionDetailScreenState extends ConsumerState<AttentionDetailScreen> {
  late bool _pinned = widget.item.pinned;
  WebViewController? _webCtrl;
  bool _webReady = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_webCtrl == null && widget.item.detailsHtml.trim().isNotEmpty) {
      _initWebView();
    }
  }

  void _initWebView() {
    try {
      final isDark = Theme.of(context).brightness == Brightness.dark;
      final bg = isDark ? '#0B0F17' : '#FFFFFF';
      final fg = isDark ? '#E8ECF4' : '#111827';
      final muted = isDark ? '#9AA4B2' : '#4B5563';
      final surface = isDark ? '#141B29' : '#F3F4F6';
      final border = isDark ? 'rgba(255,255,255,0.12)' : 'rgba(17,24,39,0.12)';
      final accent = isDark ? '#60A5FA' : '#2563EB';
      final doc = '''
<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<style>
  body { margin: 0; padding: 14px 16px; background: $bg; color: $fg; font-family: -apple-system, BlinkMacSystemFont, sans-serif; font-size: 14px; line-height: 1.55; }
  h2, h3, h4 { margin: 14px 0 6px; font-weight: 600; color: $fg; }
  h3 { font-size: 15px; }
  p { margin: 0 0 10px; }
  ul, ol { margin: 4px 0 10px; padding-left: 20px; }
  li { margin-bottom: 5px; }
  table { width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 12px; }
  th, td { padding: 6px 8px; border: 1px solid $border; text-align: left; }
  th { background: $surface; font-weight: 600; }
  code { background: $surface; padding: 1px 5px; border-radius: 4px; font-size: 12px; }
  .briefing-callout { padding: 10px 12px; border-left: 3px solid $accent; background: $surface; border-radius: 6px; margin: 10px 0; }
  .badge { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; background: $surface; color: $muted; }
  .badge-urgent { background: rgba(239,68,68,0.18); color: #EF4444; }
  .badge-warning { background: rgba(245,158,11,0.18); color: #F59E0B; }
  .badge-info { background: rgba(59,130,246,0.18); color: $accent; }
  a { color: $accent; }
</style>
</head>
<body>${widget.item.detailsHtml}</body>
</html>
''';
      final ctrl = WebViewController()
        ..setJavaScriptMode(JavaScriptMode.disabled)
        ..setBackgroundColor(Colors.transparent)
        ..loadHtmlString(doc);
      _webCtrl = ctrl;
      _webReady = true;
    } catch (_) {
      _webReady = false;
    }
  }

  Future<void> _togglePin() async {
    try {
      final updated = await ref
          .read(apiClientProvider)
          .pinAttention(widget.item.id, pinned: !_pinned);
      if (mounted) setState(() => _pinned = updated.pinned);
    } catch (_) {}
  }

  Future<void> _archive() async {
    try {
      await ref.read(apiClientProvider).archiveAttention(widget.item.id);
      if (mounted) Navigator.of(context).pop();
    } catch (_) {}
  }

  Future<void> _delete() async {
    final c = context.albertoColors;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete briefing?'),
        content: const Text('This removes the briefing from your Attention Hub.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: c.statusDanger),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).deleteAttention(widget.item.id);
      if (mounted) Navigator.of(context).pop();
    } catch (_) {}
  }

  void _followUp() {
    final seed =
        'Regarding my "${widget.item.title}" briefing from ${widget.item.sourceName}: ${widget.item.summary}';
    ref.read(chatControllerProvider.notifier).selectAgent('master');
    Navigator.of(context).pop();
    context.push('/chat');
    unawaited(ref.read(chatControllerProvider.notifier).sendMessage(seed));
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final item = widget.item;

    return Scaffold(
      backgroundColor: c.bgCanvas,
      body: SafeArea(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Container(
              height: 44,
              padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s2),
              decoration: BoxDecoration(
                color: c.bgSurface,
                border: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
              ),
              child: Row(
                children: [
                  IconButton(
                    tooltip: 'Back',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.arrow_back_rounded, size: 18, color: c.textPrimary),
                    onPressed: () => Navigator.of(context).maybePop(),
                  ),
                  Expanded(
                    child: Text(
                      item.sourceName,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        letterSpacing: -0.2,
                        color: c.textPrimary,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: _pinned ? 'Unpin' : 'Pin',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(
                      _pinned ? Icons.push_pin_rounded : Icons.push_pin_outlined,
                      size: 18,
                      color: _pinned ? c.accentPrimary : c.textSecondary,
                    ),
                    onPressed: _togglePin,
                  ),
                  IconButton(
                    tooltip: 'Archive',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.archive_outlined, size: 18, color: c.textSecondary),
                    onPressed: _archive,
                  ),
                  IconButton(
                    tooltip: 'Delete',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.delete_outline_rounded, size: 18, color: c.textSecondary),
                    onPressed: _delete,
                  ),
                ],
              ),
            ),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
          Container(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
            decoration: BoxDecoration(
              color: c.bgSurface,
              border: Border(bottom: BorderSide(color: c.borderSubtle)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.title,
                  style: TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                    color: c.textPrimary,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  item.summary,
                  style: TextStyle(fontSize: 13, color: c.textSecondary, height: 1.4),
                ),
                const SizedBox(height: 10),
                FilledButton.icon(
                  onPressed: _followUp,
                  icon: const Icon(Icons.chat_bubble_outline_rounded, size: 15),
                  label: const Text('Follow up with Butler'),
                ),
              ],
            ),
          ),
          Expanded(
            child: _webReady && _webCtrl != null
                ? WebViewWidget(controller: _webCtrl!)
                : SingleChildScrollView(
                    padding: const EdgeInsets.all(16),
                    child: MarkdownBody(
                      data: item.detailsMd.isNotEmpty ? item.detailsMd : item.summary,
                    ),
                  ),
          ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
