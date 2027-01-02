import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../api/models.dart';
import '../../shared/location/location_service.dart';
import '../../shared/notifications/local_notification_service.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';
import '../voice/voice_picker_sheet.dart';
import '../voice/voice_service.dart';
import 'server_settings_card.dart';

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  Map<String, dynamic> _pushStatus = const {};
  Map<String, dynamic> _audioStatus = const {};
  List<UserInfo> _users = const [];
  List<Map<String, dynamic>> _sessions = const [];
  List<ScheduleItem> _schedules = const [];
  String? _currentSessionId;

  @override
  void initState() {
    super.initState();
    _loadMeta();
  }

  Future<void> _loadMeta() async {
    try {
      final api = ref.read(apiClientProvider);
      final currentSid = await ref.read(authStorageProvider).readSessionId();
      final results = await Future.wait([api.fetchPushStatus(), api.fetchAudioStatus()]);
      List<UserInfo> users = const [];
      List<Map<String, dynamic>> sessions = const [];
      List<ScheduleItem> schedules = const [];
      if (ref.read(sessionProvider).currentUser?.isOwner == true) {
        try {
          users = await api.listUsers();
        } catch (_) {}
      }
      try {
        sessions = await api.listSessions();
      } catch (_) {}
      try {
        schedules = await api.listSchedules();
      } catch (_) {}
      if (mounted) {
        ref.read(voiceServiceProvider).applyServerAudioStatus(results[1]);
        unawaited(ref.read(voiceEngineProvider.notifier).autoSelectIfUnset(results[1]));
        setState(() {
          _pushStatus = results[0];
          _audioStatus = results[1];
          _users = users;
          _sessions = sessions;
          _schedules = schedules;
          _currentSessionId = currentSid;
        });
      }
    } catch (_) {}
  }

  Future<void> _showPeopleSheet() async {
    final c = context.albertoColors;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => StatefulBuilder(
        builder: (sheetCtx, setSheetState) => SafeArea(
          child: ConstrainedBox(
            constraints: BoxConstraints(
              maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.78,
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
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'People & Accounts (${_users.length})',
                          style: TextStyle(
                            fontSize: 15,
                            fontWeight: FontWeight.w600,
                            color: c.textPrimary,
                          ),
                        ),
                      ),
                      FilledButton.tonalIcon(
                        onPressed: () async {
                          await _showAddPersonDialog();
                          if (sheetCtx.mounted) setSheetState(() {});
                        },
                        icon: const Icon(Icons.person_add_outlined, size: 15),
                        label: const Text('Add'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Divider(height: 1, color: c.borderSubtle),
                  Flexible(
                    child: ListView.separated(
                      shrinkWrap: true,
                      padding: const EdgeInsets.symmetric(vertical: 6),
                      itemCount: _users.length,
                      separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                      itemBuilder: (_, i) {
                        final u = _users[i];
                        return Padding(
                          padding: const EdgeInsets.symmetric(vertical: 8),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          u.displayName,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(
                                            fontWeight: FontWeight.w600,
                                            fontSize: 13.5,
                                          ),
                                        ),
                                        Text(
                                          '@${u.username} · ${u.role}${u.isActive ? '' : ' · inactive'}',
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 11.5,
                                            color: c.textSecondary,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                  if (u.isActive)
                                    IconButton(
                                      icon: const Icon(Icons.qr_code_2, size: 18),
                                      tooltip: 'Pair Device',
                                      constraints:
                                          const BoxConstraints(minWidth: 36, minHeight: 36),
                                      padding: EdgeInsets.zero,
                                      onPressed: () => _showPairUserDialog(u),
                                    ),
                                  if (u.id != 'usr_primary' || _users.length > 1)
                                    PopupMenuButton<String>(
                                      tooltip: 'Manage account',
                                      icon: Icon(Icons.more_vert, size: 18, color: c.textSecondary),
                                      onSelected: (action) async {
                                        if (action == 'edit') {
                                          await _showEditUserDialog(u);
                                        } else if (action == 'relation') {
                                          await _showAddRelationDialog(u);
                                        } else if (action == 'toggle') {
                                          await ref.read(apiClientProvider).setUserActive(
                                                userId: u.id,
                                                isActive: !u.isActive,
                                              );
                                          await _loadMeta();
                                        }
                                        if (sheetCtx.mounted) setSheetState(() {});
                                      },
                                      itemBuilder: (_) => [
                                        if (u.id != 'usr_primary')
                                          const PopupMenuItem(
                                            value: 'edit',
                                            child: Text('Edit role / password'),
                                          ),
                                        if (_users.length > 1)
                                          const PopupMenuItem(
                                            value: 'relation',
                                            child: Text('Add relationship'),
                                          ),
                                        if (u.id != 'usr_primary')
                                          PopupMenuItem(
                                            value: 'toggle',
                                            child: Text(u.isActive ? 'Deactivate' : 'Activate'),
                                          ),
                                      ],
                                    ),
                                ],
                              ),
                              if (u.relationships.isNotEmpty) ...[
                                const SizedBox(height: 4),
                                Wrap(
                                  spacing: 6,
                                  runSpacing: 4,
                                  children: [
                                    for (final rel in u.relationships)
                                      InputChip(
                                        label: Text(
                                          '${rel.relationType} ${rel.relatedDisplayName}',
                                          style: const TextStyle(fontSize: 11),
                                        ),
                                        visualDensity: VisualDensity.compact,
                                        onDeleted: () async {
                                          await ref
                                              .read(apiClientProvider)
                                              .deleteUserRelationship(
                                                userId: u.id,
                                                relId: rel.id,
                                              );
                                          await _loadMeta();
                                          if (sheetCtx.mounted) setSheetState(() {});
                                        },
                                      ),
                                  ],
                                ),
                              ],
                            ],
                          ),
                        );
                      },
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _showServerSettingsSheet() async {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(sheetCtx).bottom),
        child: const SafeArea(
          child: SingleChildScrollView(
            padding: EdgeInsets.fromLTRB(
              AlbertoSpacing.s4,
              0,
              AlbertoSpacing.s4,
              AlbertoSpacing.s4,
            ),
            child: ServerSettingsCard(),
          ),
        ),
      ),
    );
  }

  Future<void> _showSchedulesSheet() async {
    final c = context.albertoColors;
    String? deletingId;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => StatefulBuilder(
        builder: (sheetCtx, setSheetState) => SafeArea(
          child: ConstrainedBox(
            constraints: BoxConstraints(
              maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.72,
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
                  Text(
                    'Schedules (${_schedules.length})',
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: c.textPrimary,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Divider(height: 1, color: c.borderSubtle),
                  if (_schedules.isEmpty)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 28),
                      child: Center(
                        child: Text(
                          'No active schedules. Ask Butler Master in Chat to create reminders or recurring tasks.',
                          textAlign: TextAlign.center,
                          style: TextStyle(fontSize: 12.5, color: c.textSecondary),
                        ),
                      ),
                    )
                  else
                    Flexible(
                      child: ListView.separated(
                        shrinkWrap: true,
                        padding: const EdgeInsets.symmetric(vertical: 6),
                        itemCount: _schedules.length,
                        separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                        itemBuilder: (_, idx) {
                          final s = _schedules[idx];
                          final timing = s.cronExpr ??
                              (s.runAt != null && s.runAt!.isNotEmpty ? s.runAt! : s.scheduleKind);
                          return Padding(
                            padding: const EdgeInsets.symmetric(vertical: 8),
                            child: Row(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Row(
                                        children: [
                                          Expanded(
                                            child: Text(
                                              s.title,
                                              overflow: TextOverflow.ellipsis,
                                              style: const TextStyle(
                                                fontWeight: FontWeight.w600,
                                                fontSize: 13.5,
                                              ),
                                            ),
                                          ),
                                          const SizedBox(width: 6),
                                          StatusBadge(
                                            label: s.status,
                                            tone: s.status == 'active'
                                                ? BadgeTone.online
                                                : BadgeTone.offline,
                                          ),
                                        ],
                                      ),
                                      const SizedBox(height: 3),
                                      Text(
                                        timing,
                                        style: AlbertoTypography.mono(
                                          fontSize: 11,
                                          color: c.textSecondary,
                                        ),
                                      ),
                                      if (s.promptOrMessage.isNotEmpty) ...[
                                        const SizedBox(height: 4),
                                        Text(
                                          s.promptOrMessage,
                                          maxLines: 2,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 12,
                                            color: c.textSecondary,
                                          ),
                                        ),
                                      ],
                                    ],
                                  ),
                                ),
                                IconButton(
                                  tooltip: 'Delete schedule',
                                  icon: Icon(
                                    Icons.delete_outline,
                                    size: 18,
                                    color: c.statusDanger,
                                  ),
                                  onPressed: deletingId == s.id
                                      ? null
                                      : () async {
                                          final confirmed = await showDialog<bool>(
                                            context: sheetCtx,
                                            builder: (ctx) => AlertDialog(
                                              title: const Text('Delete schedule?'),
                                              content: Text('Remove "${s.title}" permanently?'),
                                              actions: [
                                                TextButton(
                                                  onPressed: () => Navigator.pop(ctx, false),
                                                  child: const Text('Cancel'),
                                                ),
                                                FilledButton(
                                                  style: FilledButton.styleFrom(
                                                    backgroundColor: c.statusDanger,
                                                  ),
                                                  onPressed: () => Navigator.pop(ctx, true),
                                                  child: const Text('Delete'),
                                                ),
                                              ],
                                            ),
                                          );
                                          if (confirmed != true) return;
                                          setSheetState(() => deletingId = s.id);
                                          try {
                                            await ref.read(apiClientProvider).deleteSchedule(s.id);
                                            await _loadMeta();
                                          } finally {
                                            if (sheetCtx.mounted) {
                                              setSheetState(() => deletingId = null);
                                            }
                                          }
                                        },
                                ),
                              ],
                            ),
                          );
                        },
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _navRow({
    required IconData icon,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
    required AlbertoColors c,
    String? badge,
  }) {
    return InkWell(
      borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.all(AlbertoSpacing.s3),
        child: Row(
          children: [
            Container(
              width: 28,
              height: 28,
              decoration: BoxDecoration(
                color: c.accentPrimary.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
              ),
              child: Icon(icon, size: 16, color: c.accentPrimary),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                  ),
                  Text(
                    subtitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                  ),
                ],
              ),
            ),
            if (badge != null) ...[
              StatusBadge(label: badge, tone: BadgeTone.neutral),
              const SizedBox(width: 4),
            ],
            Icon(Icons.chevron_right_rounded, size: 18, color: c.textSecondary),
          ],
        ),
      ),
    );
  }

  IconData _platformIcon(String platform) {
    final p = platform.toLowerCase();
    if (p.contains('android') || p.contains('ios') || p.contains('mobile')) {
      return Icons.smartphone_outlined;
    }
    if (p.contains('web') || p.contains('desktop') || p.contains('mac') || p.contains('win')) {
      return Icons.computer_outlined;
    }
    return Icons.devices_other_outlined;
  }

  Future<void> _showActiveDevicesSheet() async {
    final c = context.albertoColors;
    var revokingAll = false;
    String? revokingId;

    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) {
        return StatefulBuilder(
          builder: (sheetCtx, setSheetState) {
            final sorted = [..._sessions]..sort((a, b) {
                final aCur = (a['id'] ?? '').toString() == _currentSessionId;
                final bCur = (b['id'] ?? '').toString() == _currentSessionId;
                if (aCur && !bCur) return -1;
                if (!aCur && bCur) return 1;
                return 0;
              });
            final otherIds = [
              for (final s in sorted)
                if ((s['id'] ?? '').toString().isNotEmpty &&
                    (s['id'] ?? '').toString() != _currentSessionId)
                  (s['id'] ?? '').toString(),
            ];

            return SafeArea(
              child: ConstrainedBox(
                constraints: BoxConstraints(
                  maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.72,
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
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              'Active Devices (${sorted.length})',
                              style: TextStyle(
                                fontSize: 15,
                                fontWeight: FontWeight.w600,
                                color: c.textPrimary,
                              ),
                            ),
                          ),
                          if (otherIds.isNotEmpty)
                            TextButton(
                              style: TextButton.styleFrom(foregroundColor: c.statusDanger),
                              onPressed: revokingAll
                                  ? null
                                  : () async {
                                      final confirmed = await showDialog<bool>(
                                        context: sheetCtx,
                                        builder: (ctx) => AlertDialog(
                                          title: const Text('Revoke other devices?'),
                                          content: Text(
                                            'Sign out ${otherIds.length} other ${otherIds.length == 1 ? 'device' : 'devices'}? This device will stay signed in.',
                                          ),
                                          actions: [
                                            TextButton(
                                              onPressed: () => Navigator.pop(ctx, false),
                                              child: const Text('Cancel'),
                                            ),
                                            FilledButton(
                                              style: FilledButton.styleFrom(
                                                backgroundColor: c.statusDanger,
                                              ),
                                              onPressed: () => Navigator.pop(ctx, true),
                                              child: const Text('Revoke all'),
                                            ),
                                          ],
                                        ),
                                      );
                                      if (confirmed != true) return;
                                      setSheetState(() => revokingAll = true);
                                      final api = ref.read(apiClientProvider);
                                      for (final sid in otherIds) {
                                        try {
                                          await api.revokeSession(sid);
                                        } catch (_) {}
                                      }
                                      await _loadMeta();
                                      if (sheetCtx.mounted) {
                                        setSheetState(() => revokingAll = false);
                                      }
                                    },
                              child: Text(revokingAll ? 'Revoking…' : 'Revoke others'),
                            ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      Divider(height: 1, color: c.borderSubtle),
                      if (sorted.isEmpty)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 24),
                          child: Text(
                            'No active device sessions.',
                            style: TextStyle(fontSize: 13, color: c.textSecondary),
                          ),
                        )
                      else
                        Flexible(
                          child: ListView.separated(
                            shrinkWrap: true,
                            padding: const EdgeInsets.symmetric(vertical: 4),
                            itemCount: sorted.length,
                            separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                            itemBuilder: (_, idx) {
                              final s = sorted[idx];
                              final sid = (s['id'] ?? '').toString();
                              final isCurrent =
                                  _currentSessionId != null && sid == _currentSessionId;
                              final deviceName = (s['device_name'] ?? 'Device').toString();
                              final platform = (s['platform'] ?? '').toString().trim();
                              final userName = (s['user'] is Map
                                      ? ((s['user'] as Map)['display_name'] ?? '')
                                      : '')
                                  .toString()
                                  .trim();
                              final metaParts = [
                                if (platform.isNotEmpty) platform,
                                if (userName.isNotEmpty) userName,
                              ].join(' · ');

                              return Padding(
                                padding: const EdgeInsets.symmetric(vertical: 8),
                                child: Row(
                                  children: [
                                    Container(
                                      width: 30,
                                      height: 30,
                                      decoration: BoxDecoration(
                                        color: (isCurrent ? c.accentPrimary : c.textSecondary)
                                            .withValues(alpha: 0.12),
                                        borderRadius:
                                            BorderRadius.circular(AlbertoSpacing.radiusSm),
                                      ),
                                      child: Icon(
                                        _platformIcon(platform),
                                        size: 16,
                                        color: isCurrent ? c.accentPrimary : c.textSecondary,
                                      ),
                                    ),
                                    const SizedBox(width: 10),
                                    Expanded(
                                      child: Column(
                                        crossAxisAlignment: CrossAxisAlignment.start,
                                        children: [
                                          Row(
                                            children: [
                                              Flexible(
                                                child: Text(
                                                  deviceName,
                                                  overflow: TextOverflow.ellipsis,
                                                  style: const TextStyle(
                                                    fontWeight: FontWeight.w600,
                                                    fontSize: 13,
                                                  ),
                                                ),
                                              ),
                                              if (isCurrent) ...[
                                                const SizedBox(width: 6),
                                                const StatusBadge(
                                                  label: 'THIS DEVICE',
                                                  tone: BadgeTone.online,
                                                ),
                                              ],
                                            ],
                                          ),
                                          if (metaParts.isNotEmpty)
                                            Text(
                                              metaParts,
                                              overflow: TextOverflow.ellipsis,
                                              style: TextStyle(
                                                fontSize: 11.5,
                                                color: c.textSecondary,
                                              ),
                                            ),
                                        ],
                                      ),
                                    ),
                                    if (!isCurrent)
                                      TextButton(
                                        style: TextButton.styleFrom(
                                          foregroundColor: c.statusDanger,
                                        ),
                                        onPressed: revokingAll || revokingId == sid
                                            ? null
                                            : () async {
                                                if (sid.isEmpty) return;
                                                setSheetState(() => revokingId = sid);
                                                try {
                                                  await ref
                                                      .read(apiClientProvider)
                                                      .revokeSession(sid);
                                                  await _loadMeta();
                                                } finally {
                                                  if (sheetCtx.mounted) {
                                                    setSheetState(() => revokingId = null);
                                                  }
                                                }
                                              },
                                        child: Text(revokingId == sid ? '…' : 'Revoke'),
                                      ),
                                  ],
                                ),
                              );
                            },
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            );
          },
        );
      },
    );
  }

  Future<void> _showAddPersonDialog() async {
    final nameCtrl = TextEditingController();
    final userCtrl = TextEditingController();
    final passCtrl = TextEditingController();
    var role = 'adult';

    final created = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Add Household Person'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: nameCtrl,
                decoration: const InputDecoration(labelText: 'Display Name'),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: userCtrl,
                decoration: const InputDecoration(labelText: 'Username'),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: passCtrl,
                obscureText: true,
                decoration: const InputDecoration(labelText: 'Password (min 4 chars)'),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: role,
                decoration: const InputDecoration(labelText: 'Role'),
                items: const [
                  DropdownMenuItem(value: 'adult', child: Text('Adult (sees all household data)')),
                  DropdownMenuItem(value: 'child', child: Text('Child (shared + own data only)')),
                ],
                onChanged: (v) {
                  if (v != null) setDialogState(() => role = v);
                },
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                if (nameCtrl.text.trim().isEmpty ||
                    userCtrl.text.trim().isEmpty ||
                    passCtrl.text.length < 4) {
                  return;
                }
                await ref.read(apiClientProvider).createUser(
                      username: userCtrl.text.trim(),
                      displayName: nameCtrl.text.trim(),
                      password: passCtrl.text,
                      role: role,
                    );
                if (ctx.mounted) Navigator.pop(ctx, true);
              },
              child: const Text('Create'),
            ),
          ],
        ),
      ),
    );
    if (created == true) {
      await _loadMeta();
    }
  }

  Future<void> _showEditMyProfileDialog(UserInfo user) async {
    final api = ref.read(apiClientProvider);
    final initialPers = await api.fetchMyPersonality().catchError((_) => '');
    if (!mounted) return;
    final nameCtrl = TextEditingController(text: user.displayName);
    final emailCtrl = TextEditingController(text: user.email);
    final dobCtrl = TextEditingController(text: user.dob);
    final relCtrl = TextEditingController(text: user.relationshipLabel);
    final schoolCtrl = TextEditingController(text: user.schoolOrWork);
    final tgCtrl = TextEditingController(text: user.telegramUserId);
    final persCtrl = TextEditingController(text: initialPers);
    var avatarStyle =
        (user.avatarStyle == 'male' || user.avatarStyle == 'female') ? user.avatarStyle : 'neutral';

    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('My Profile & Personality'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Display Name')),
                const SizedBox(height: 10),
                TextField(controller: emailCtrl, decoration: const InputDecoration(labelText: 'Email')),
                const SizedBox(height: 10),
                TextField(controller: dobCtrl, decoration: const InputDecoration(labelText: 'DOB (YYYY-MM-DD)')),
                const SizedBox(height: 10),
                TextField(controller: relCtrl, decoration: const InputDecoration(labelText: 'Family Role')),
                const SizedBox(height: 10),
                TextField(controller: schoolCtrl, decoration: const InputDecoration(labelText: 'School / Class / Work')),
                const SizedBox(height: 10),
                TextField(controller: tgCtrl, decoration: const InputDecoration(labelText: 'Telegram User ID')),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: avatarStyle,
                  decoration: const InputDecoration(labelText: '3D Avatar Style'),
                  items: const [
                    DropdownMenuItem(value: 'neutral', child: Text('Neutral')),
                    DropdownMenuItem(value: 'male', child: Text('Male')),
                    DropdownMenuItem(value: 'female', child: Text('Female')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => avatarStyle = v);
                  },
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: persCtrl,
                  maxLines: 5,
                  decoration: const InputDecoration(
                    labelText: 'personality.md',
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                await api.updateMyProfile(
                  displayName: nameCtrl.text.trim().isEmpty ? null : nameCtrl.text.trim(),
                  email: emailCtrl.text.trim(),
                  dob: dobCtrl.text.trim(),
                  relationshipLabel: relCtrl.text.trim(),
                  schoolOrWork: schoolCtrl.text.trim(),
                  avatarStyle: avatarStyle,
                  telegramUserId: tgCtrl.text.trim(),
                );
                await api.saveMyPersonality(persCtrl.text);
                if (ctx.mounted) Navigator.pop(ctx, true);
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
    if (saved == true && mounted) {
      await ref.read(sessionProvider.notifier).syncBootstrap();
      await _loadMeta();
    }
  }

  Future<void> _showPairUserDialog(UserInfo person) async {
    try {
      final res = await ref.read(apiClientProvider).createQrPair(targetUserId: person.id);
      if (!mounted) return;
      final code = (res['pair_code'] ?? '').toString();
      final baseUrl = (res['base_url'] ?? '').toString();
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Pair Device for ${person.displayName}'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('60-second single-use pairing code:'),
              const SizedBox(height: 8),
              SelectableText(
                code,
                style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
              ),
              const SizedBox(height: 8),
              Text('Hub: $baseUrl', style: const TextStyle(fontSize: 12)),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
          ],
        ),
      );
    } catch (_) {}
  }

  Future<void> _showEditUserDialog(UserInfo person) async {
    var role = person.role == 'child' ? 'child' : 'adult';
    final passCtrl = TextEditingController();
    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text('Edit ${person.displayName}'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButtonFormField<String>(
                initialValue: role,
                decoration: const InputDecoration(labelText: 'Role'),
                items: const [
                  DropdownMenuItem(value: 'adult', child: Text('Adult')),
                  DropdownMenuItem(value: 'child', child: Text('Child')),
                ],
                onChanged: (v) {
                  if (v != null) setDialogState(() => role = v);
                },
              ),
              const SizedBox(height: 8),
              TextField(
                controller: passCtrl,
                obscureText: true,
                decoration: const InputDecoration(
                  labelText: 'Reset Password (optional)',
                  hintText: 'Leave blank to keep',
                ),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                await ref.read(apiClientProvider).updateUser(
                      userId: person.id,
                      role: role,
                      password: passCtrl.text.trim().isEmpty ? null : passCtrl.text,
                    );
                if (ctx.mounted) Navigator.pop(ctx, true);
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
    if (saved == true) {
      await _loadMeta();
    }
  }

  Future<void> _showAddRelationDialog(UserInfo person) async {
    final others = _users.where((x) => x.id != person.id).toList();
    if (others.isEmpty) return;
    var targetId = others.first.id;
    var relationType = 'parent_of';

    final added = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text('Add Relationship for ${person.displayName}'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButtonFormField<String>(
                initialValue: relationType,
                decoration: const InputDecoration(labelText: 'Relation'),
                items: const [
                  DropdownMenuItem(value: 'parent_of', child: Text('parent_of')),
                  DropdownMenuItem(value: 'child_of', child: Text('child_of')),
                  DropdownMenuItem(value: 'spouse_of', child: Text('spouse_of')),
                  DropdownMenuItem(value: 'sibling_of', child: Text('sibling_of')),
                ],
                onChanged: (v) {
                  if (v != null) setDialogState(() => relationType = v);
                },
              ),
              const SizedBox(height: 8),
              DropdownButtonFormField<String>(
                initialValue: targetId,
                decoration: const InputDecoration(labelText: 'Person'),
                items: [
                  for (final o in others)
                    DropdownMenuItem(value: o.id, child: Text(o.displayName)),
                ],
                onChanged: (v) {
                  if (v != null) setDialogState(() => targetId = v);
                },
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                await ref.read(apiClientProvider).addUserRelationship(
                      userId: person.id,
                      relatedUserId: targetId,
                      relationType: relationType,
                    );
                if (ctx.mounted) Navigator.pop(ctx, true);
              },
              child: const Text('Add'),
            ),
          ],
        ),
      ),
    );
    if (added == true) {
      await _loadMeta();
    }
  }

  Future<void> _confirmSignOut() async {
    final c = context.albertoColors;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Sign out?'),
        content: const Text(
          'This will revoke this device session on the Hub. You will need to sign in or scan a QR code again.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: c.statusDanger),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Sign out'),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      await ref.read(sessionProvider.notifier).logout();
    }
  }

  Widget _sectionLabel(String text, AlbertoColors c) {
    return Padding(
      padding: const EdgeInsets.only(left: 2, bottom: 6),
      child: Text(
        text.toUpperCase(),
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w600,
          letterSpacing: 0.7,
          color: c.textSecondary,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final themeMode = ref.watch(themeModeProvider);
    final voiceEngine = ref.watch(voiceEngineProvider);
    final alertTone = ref.watch(alertToneProvider);
    final currentUser = ref.watch(sessionProvider).currentUser;
    final c = context.albertoColors;
    final wsPushEnabled = _pushStatus['ws_push_enabled'] == true;
    final fcmEnabled = _pushStatus['enabled'] == true;
    final pushEnabled = wsPushEnabled || fcmEnabled;
    final pushProvider = fcmEnabled
        ? (_pushStatus['provider'] ?? 'fcm').toString()
        : (wsPushEnabled ? 'websocket' : 'none');
    final sttModel = (_audioStatus['stt_model'] ?? 'whisper').toString();
    final ttsModel = (_audioStatus['tts_model'] ?? 'kokoro').toString();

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
                Icon(Icons.settings_outlined, size: 16, color: c.accentPrimary),
                const SizedBox(width: 6),
                Text(
                  'Settings',
                  style: TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                    letterSpacing: -0.2,
                    color: c.textPrimary,
                  ),
                ),
              ],
            ),
          ),
          Expanded(
            child: RefreshIndicator(
              onRefresh: () async {
                await Future.wait([
                  ref.read(sessionProvider.notifier).syncBootstrap(),
                  _loadMeta(),
                ]);
              },
              child: ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.fromLTRB(
                  AlbertoSpacing.s3,
                  AlbertoSpacing.s3,
                  AlbertoSpacing.s3,
                  AlbertoSpacing.s6,
                ),
                children: [
          if (currentUser != null) ...[
            _sectionLabel('Signed-In Person', c),
            SurfaceCard(
              child: Row(
                children: [
                  CircleAvatar(
                    radius: 18,
                    backgroundColor: c.accentPrimary.withValues(alpha: 0.16),
                    child: Text(
                      currentUser.displayName.isNotEmpty
                          ? currentUser.displayName[0].toUpperCase()
                          : '?',
                      style: TextStyle(
                        color: c.accentPrimary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          currentUser.displayName,
                          style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14.5),
                        ),
                        Text(
                          '@${currentUser.username}',
                          style: TextStyle(fontSize: 12, color: c.textSecondary),
                        ),
                      ],
                    ),
                  ),
                  StatusBadge(
                    label: currentUser.role.toUpperCase(),
                    tone: currentUser.isOwner
                        ? BadgeTone.online
                        : currentUser.isChild
                            ? BadgeTone.approval
                            : BadgeTone.neutral,
                  ),
                  IconButton(
                    icon: const Icon(Icons.edit_outlined, size: 18),
                    tooltip: 'Edit Profile & Personality',
                    onPressed: () => _showEditMyProfileDialog(currentUser),
                  ),
                ],
              ),
            ),
            const SizedBox(height: AlbertoSpacing.s4),
          ],
          _sectionLabel('Household & Server', c),
          SurfaceCard(
            padding: EdgeInsets.zero,
            child: Column(
              children: [
                if (currentUser?.isOwner == true) ...[
                  _navRow(
                    icon: Icons.group_outlined,
                    title: 'People & Accounts',
                    subtitle:
                        '${_users.length} household ${_users.length == 1 ? 'member' : 'members'} · roles & QR pairing',
                    badge: '${_users.length}',
                    onTap: _showPeopleSheet,
                    c: c,
                  ),
                  Divider(height: 1, color: c.borderSubtle),
                ],
                if (_sessions.isNotEmpty) ...[
                  _navRow(
                    icon: Icons.devices_outlined,
                    title: 'Active Devices',
                    subtitle:
                        '${_sessions.length} signed-in ${_sessions.length == 1 ? 'device' : 'devices'} · tap to manage',
                    badge: '${_sessions.length}',
                    onTap: _showActiveDevicesSheet,
                    c: c,
                  ),
                  Divider(height: 1, color: c.borderSubtle),
                ],
                _navRow(
                  icon: Icons.alarm_outlined,
                  title: 'Clock & Reminders',
                  subtitle: 'Alarms, timers, reminders & stopwatch',
                  onTap: () => context.push('/reminders'),
                  c: c,
                ),
                Divider(height: 1, color: c.borderSubtle),
                _navRow(
                  icon: Icons.schedule_outlined,
                  title: 'Workflow Schedules',
                  subtitle: _schedules.isEmpty
                      ? 'No active workflow schedules'
                      : '${_schedules.length} active ${_schedules.length == 1 ? 'workflow' : 'workflows'}',
                  badge: _schedules.isNotEmpty ? '${_schedules.length}' : null,
                  onTap: _showSchedulesSheet,
                  c: c,
                ),
                Divider(height: 1, color: c.borderSubtle),
                _navRow(
                  icon: Icons.dns_outlined,
                  title: 'Hub & Village Server',
                  subtitle: ref.watch(sessionProvider).baseUrl.isNotEmpty
                      ? ref.watch(sessionProvider).baseUrl
                      : 'Configure API endpoint & Web UI port',
                  onTap: _showServerSettingsSheet,
                  c: c,
                ),
                Divider(height: 1, color: c.borderSubtle),
                _navRow(
                  icon: Icons.map_outlined,
                  title: 'Saved Places & Map',
                  subtitle: 'Pin Home, Office & preview routes',
                  onTap: () => context.push('/map'),
                  c: c,
                ),
                Divider(height: 1, color: c.borderSubtle),
                _navRow(
                  icon: Icons.monitor_heart_outlined,
                  title: 'Observability',
                  subtitle: 'Live events, MCP drift & Memory Harvest runs',
                  onTap: () => context.push('/observability'),
                  c: c,
                ),
                Divider(height: 1, color: c.borderSubtle),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                  child: Row(
                    children: [
                      Container(
                        width: 28,
                        height: 28,
                        decoration: BoxDecoration(
                          color: c.accentPrimary.withValues(alpha: 0.14),
                          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        ),
                        child: Icon(Icons.my_location_outlined, size: 16, color: c.accentPrimary),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'Share GPS with Maps',
                              style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                            ),
                            Text(
                              'Send current GPS per turn for directions (never stored)',
                              style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                            ),
                          ],
                        ),
                      ),
                      Switch.adaptive(
                        value: ref.watch(shareLocationProvider),
                        onChanged: (val) async {
                          final messenger = ScaffoldMessenger.of(context);
                          final ok = await ref.read(shareLocationProvider.notifier).setEnabled(val);
                          if (val && !ok && mounted) {
                            messenger.showSnackBar(
                              const SnackBar(
                                content: Text('Location permission denied or GPS disabled'),
                              ),
                            );
                          }
                        },
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s4),
          _sectionLabel('Appearance', c),
          SurfaceCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      width: 28,
                      height: 28,
                      decoration: BoxDecoration(
                        color: c.accentPrimary.withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                      ),
                      child: Icon(Icons.palette_outlined, size: 16, color: c.accentPrimary),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            'Theme',
                            style: TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
                          ),
                          Text(
                            'Follow device setting or choose Light / Dark',
                            style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: AlbertoSpacing.s3),
                AlbertoSegmentedControl<ThemeMode>(
                  value: themeMode,
                  onChanged: (v) => ref.read(themeModeProvider.notifier).setThemeMode(v),
                  options: const [
                    SegmentOption(
                      value: ThemeMode.system,
                      label: 'System',
                      icon: Icons.brightness_auto_outlined,
                    ),
                    SegmentOption(
                      value: ThemeMode.light,
                      label: 'Light',
                      icon: Icons.light_mode_outlined,
                    ),
                    SegmentOption(
                      value: ThemeMode.dark,
                      label: 'Dark',
                      icon: Icons.dark_mode_outlined,
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s4),
          _sectionLabel('Hub Capabilities', c),
          SurfaceCard(
            padding: EdgeInsets.zero,
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.all(AlbertoSpacing.s3),
                  child: Row(
                    children: [
                      Container(
                        width: 28,
                        height: 28,
                        decoration: BoxDecoration(
                          color: (pushEnabled ? c.statusOnline : c.statusOffline)
                              .withValues(alpha: 0.14),
                          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        ),
                        child: Icon(
                          Icons.notifications_outlined,
                          size: 16,
                          color: pushEnabled ? c.statusOnline : c.textSecondary,
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'Push Alerts',
                              style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                            ),
                            Text(
                              'In-app WebSocket & local alerts',
                              style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                            ),
                          ],
                        ),
                      ),
                      StatusBadge(
                        label: pushProvider,
                        tone: pushEnabled ? BadgeTone.online : BadgeTone.offline,
                      ),
                    ],
                  ),
                ),
                Divider(height: 1, color: c.borderSubtle),
                Padding(
                  padding: const EdgeInsets.all(AlbertoSpacing.s3),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            width: 28,
                            height: 28,
                            decoration: BoxDecoration(
                              color: c.accentPrimary.withValues(alpha: 0.14),
                              borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                            ),
                            child: Icon(Icons.alarm_outlined, size: 16, color: c.accentPrimary),
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                const Text(
                                  'Alarm & Reminder Tone',
                                  style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                                ),
                                Text(
                                  'Timers loop on Alarm stream until dismissed',
                                  style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                                ),
                              ],
                            ),
                          ),
                          TextButton.icon(
                            onPressed: () {
                              unawaited(
                                ref.read(localNotificationServiceProvider).testTone(alertTone),
                              );
                            },
                            style: TextButton.styleFrom(
                              visualDensity: VisualDensity.compact,
                              padding: const EdgeInsets.symmetric(horizontal: 8),
                            ),
                            icon: const Icon(Icons.volume_up_outlined, size: 15),
                            label: const Text('Test', style: TextStyle(fontSize: 12)),
                          ),
                        ],
                      ),
                      const SizedBox(height: AlbertoSpacing.s2),
                      Wrap(
                        spacing: 6,
                        runSpacing: 6,
                        children: [
                          for (final opt in AlertToneOption.all)
                            ChoiceChip(
                              label: Text(opt.label, style: const TextStyle(fontSize: 12)),
                              selected: alertTone == opt.id,
                              visualDensity: VisualDensity.compact,
                              onSelected: (_) {
                                unawaited(
                                  ref.read(alertToneProvider.notifier).setTone(opt.id),
                                );
                              },
                            ),
                        ],
                      ),
                    ],
                  ),
                ),
                Divider(height: 1, color: c.borderSubtle),
                Padding(
                  padding: const EdgeInsets.all(AlbertoSpacing.s3),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            width: 28,
                            height: 28,
                            decoration: BoxDecoration(
                              color: c.accentPrimary.withValues(alpha: 0.14),
                              borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                            ),
                            child: Icon(Icons.mic_none_outlined, size: 16, color: c.accentPrimary),
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                const Text(
                                  'Voice Engine',
                                  style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                                ),
                                Text(
                                  voiceEngine == 'device'
                                      ? 'On-device STT & TTS (instant)'
                                      : 'On-device STT · Hub TTS ($ttsModel)',
                                  style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                                ),
                              ],
                            ),
                          ),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                            decoration: BoxDecoration(
                              color: c.bgElevated,
                              borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                              border: Border.all(color: c.borderSubtle),
                            ),
                            child: Text(
                              '$sttModel · $ttsModel',
                              style: AlbertoTypography.mono(
                                fontSize: 10.5,
                                color: c.textSecondary,
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: AlbertoSpacing.s3),
                      AlbertoSegmentedControl<String>(
                        value: voiceEngine,
                        onChanged: (v) {
                          ref.read(voiceEngineProvider.notifier).setEngine(v);
                          ref.read(voiceLocaleProvider.notifier).setLocale('');
                          ref.read(voiceIdProvider.notifier).setVoiceId('');
                        },
                        options: const [
                          SegmentOption(
                            value: 'device',
                            label: 'On-Device',
                            icon: Icons.smartphone_outlined,
                          ),
                          SegmentOption(
                            value: 'hub',
                            label: 'Hub (Kokoro)',
                            icon: Icons.dns_outlined,
                          ),
                        ],
                      ),
                      const SizedBox(height: AlbertoSpacing.s2),
                      InkWell(
                        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        onTap: () => showVoicePickerSheet(context, ref),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(vertical: 6),
                          child: Row(
                            children: [
                              Icon(
                                Icons.record_voice_over_outlined,
                                size: 15,
                                color: c.textSecondary,
                              ),
                              const SizedBox(width: 8),
                              const Text(
                                'Voice',
                                style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w500),
                              ),
                              const Spacer(),
                              Text(
                                voiceDisplayLabel(
                                  ref.watch(voiceIdProvider),
                                  isHub: voiceEngine == 'hub',
                                ),
                                style: TextStyle(fontSize: 12, color: c.accentPrimary),
                              ),
                              const SizedBox(width: 4),
                              Icon(Icons.chevron_right_rounded, size: 16, color: c.textSecondary),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s4),
          _sectionLabel('Session', c),
          SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 9),
                side: BorderSide(color: c.statusDanger.withValues(alpha: 0.45)),
                foregroundColor: c.statusDanger,
              ),
              onPressed: _confirmSignOut,
              icon: const Icon(Icons.logout, size: 16),
              label: const Text('Sign Out & Revoke Device Session'),
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s3),
          Center(
            child: Text(
              'Alberto v2 · Mobile Client',
              style: TextStyle(fontSize: 11, color: c.textSecondary),
            ),
          ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
