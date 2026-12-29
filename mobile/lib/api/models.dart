// Typed Dart DTOs mirroring Alberto v2 `/api/v1/openapi.json` contract.

import 'dart:convert';

class UserRelationshipInfo {
  const UserRelationshipInfo({
    required this.id,
    required this.userId,
    required this.relatedUserId,
    required this.relatedDisplayName,
    required this.relationType,
  });

  final String id;
  final String userId;
  final String relatedUserId;
  final String relatedDisplayName;
  final String relationType;

  factory UserRelationshipInfo.fromJson(Map<String, dynamic> json) {
    return UserRelationshipInfo(
      id: (json['id'] ?? '').toString(),
      userId: (json['user_id'] ?? '').toString(),
      relatedUserId: (json['related_user_id'] ?? '').toString(),
      relatedDisplayName: (json['related_display_name'] ?? '').toString(),
      relationType: (json['relation_type'] ?? '').toString(),
    );
  }
}

class UserInfo {
  const UserInfo({
    required this.id,
    required this.username,
    required this.displayName,
    required this.role,
    this.isActive = true,
    this.email = '',
    this.dob = '',
    this.relationshipLabel = '',
    this.schoolOrWork = '',
    this.notes = '',
    this.avatarColor = '#38bdf8',
    this.avatarStyle = 'neutral',
    this.telegramUserId = '',
    this.relationships = const [],
  });

  final String id;
  final String username;
  final String displayName;
  final String role;
  final bool isActive;
  final String email;
  final String dob;
  final String relationshipLabel;
  final String schoolOrWork;
  final String notes;
  final String avatarColor;
  final String avatarStyle;
  final String telegramUserId;
  final List<UserRelationshipInfo> relationships;

  bool get isOwner => role == 'owner';
  bool get isChild => role == 'child';

  factory UserInfo.fromJson(Map<String, dynamic> json) {
    final rawRels = (json['relationships'] as List<dynamic>? ?? const []);
    return UserInfo(
      id: (json['id'] ?? '').toString(),
      username: (json['username'] ?? '').toString(),
      displayName: (json['display_name'] ?? json['username'] ?? '').toString(),
      role: (json['role'] ?? 'owner').toString(),
      isActive: json['is_active'] != false,
      email: (json['email'] ?? '').toString(),
      dob: (json['dob'] ?? '').toString(),
      relationshipLabel: (json['relationship_label'] ?? '').toString(),
      schoolOrWork: (json['school_or_work'] ?? '').toString(),
      notes: (json['notes'] ?? '').toString(),
      avatarColor: (json['avatar_color'] ?? '#38bdf8').toString(),
      avatarStyle: (json['avatar_style'] ?? 'neutral').toString(),
      telegramUserId: (json['telegram_user_id'] ?? '').toString(),
      relationships: rawRels
          .whereType<Map<String, dynamic>>()
          .map(UserRelationshipInfo.fromJson)
          .toList(),
    );
  }
}

class AuthTokens {
  const AuthTokens({
    required this.accessToken,
    required this.refreshToken,
    required this.sessionId,
    this.user,
  });

  final String accessToken;
  final String refreshToken;
  final String sessionId;
  final UserInfo? user;

  factory AuthTokens.fromJson(Map<String, dynamic> json) {
    final session = json['session'] as Map<String, dynamic>?;
    final rawUser = session?['user'] as Map<String, dynamic>?;
    return AuthTokens(
      accessToken: (json['access_token'] ?? '').toString(),
      refreshToken: (json['refresh_token'] ?? '').toString(),
      sessionId: (json['session_id'] ?? session?['id'] ?? '').toString(),
      user: rawUser != null ? UserInfo.fromJson(rawUser) : null,
    );
  }
}

class QrPairPayload {
  const QrPairPayload({
    required this.baseUrl,
    required this.pairCode,
    this.lanVpnHint,
  });

  final String baseUrl;
  final String pairCode;
  final String? lanVpnHint;

  factory QrPairPayload.fromJson(Map<String, dynamic> json) {
    final rawUrl = (json['base_url'] ?? json['server_url'] ?? '').toString().trim();
    final code = (json['pair_code'] ?? '').toString().trim();
    if (rawUrl.isEmpty || code.isEmpty) {
      throw const FormatException('Invalid Alberto QR pairing payload');
    }
    return QrPairPayload(
      baseUrl: rawUrl.replaceAll(RegExp(r'/+$'), ''),
      pairCode: code,
      lanVpnHint: json['lan_vpn_hint']?.toString(),
    );
  }
}

class AgentSummary {
  const AgentSummary({
    required this.id,
    required this.name,
    required this.role,
    required this.status,
    this.category = 'utility',
    this.summary = '',
    this.llmEndpointId,
    this.modelName,
  });

  final String id;
  final String name;
  final String role;
  final String status;
  final String category;
  final String summary;
  final String? llmEndpointId;
  final String? modelName;

  bool get isMinion => category == 'minion' || role == 'minion';
  bool get isScout => category == 'scout' || id.startsWith('scout_');
  bool get isSoulPlanner => category == 'soul_planner' || id == 'soul-agent';
  bool get isChattable => !isMinion && !isScout && !isSoulPlanner;

  AgentSummary copyWith({
    String? status,
    String? llmEndpointId,
    String? modelName,
  }) {
    return AgentSummary(
      id: id,
      name: name,
      role: role,
      status: status ?? this.status,
      category: category,
      summary: summary,
      llmEndpointId: llmEndpointId ?? this.llmEndpointId,
      modelName: modelName ?? this.modelName,
    );
  }

  factory AgentSummary.fromJson(Map<String, dynamic> json) {
    return AgentSummary(
      id: (json['id'] ?? '').toString(),
      name: (json['name'] ?? json['id'] ?? '').toString(),
      role: (json['role'] ?? 'specialist').toString(),
      status: (json['status'] ?? json['lifecycle_status'] ?? 'offline').toString(),
      category: (json['category'] ?? 'utility').toString(),
      summary: (json['summary'] ?? '').toString(),
      llmEndpointId: json['llm_endpoint_id']?.toString(),
      modelName: json['model_name']?.toString(),
    );
  }
}

class ApprovalItem {
  const ApprovalItem({
    required this.id,
    required this.agentId,
    required this.toolName,
    required this.toolArgsHash,
    required this.status,
    required this.summary,
    this.agentName = '',
    this.reason = '',
    this.toolArgs = const {},
    this.createdAt = '',
    this.expiresAt = '',
    this.resolvedAt = '',
    this.decidedBy = '',
  });

  final String id;
  final String agentId;
  final String agentName;
  final String toolName;
  final String toolArgsHash;
  final String status;
  final String summary;
  final String reason;
  final Map<String, dynamic> toolArgs;
  final String createdAt;
  final String expiresAt;
  final String resolvedAt;
  final String decidedBy;

  String get displayAgent => agentName.isNotEmpty ? agentName : agentId;

  factory ApprovalItem.fromJson(Map<String, dynamic> json) {
    Map<String, dynamic> parsedArgs = const {};
    final rawArgs = json['tool_args'] ?? json['tool_args_json'];
    if (rawArgs is Map) {
      parsedArgs = Map<String, dynamic>.from(rawArgs);
    } else if (rawArgs is String && rawArgs.trim().isNotEmpty) {
      try {
        final decoded = jsonDecode(rawArgs);
        if (decoded is Map) {
          parsedArgs = Map<String, dynamic>.from(decoded);
        }
      } catch (_) {}
    }

    final agentId = (json['agent_id'] ?? '').toString();
    final agentName = (json['agent_name'] ?? '').toString();
    return ApprovalItem(
      id: (json['id'] ?? '').toString(),
      agentId: agentId,
      agentName: agentName.isNotEmpty ? agentName : agentId,
      toolName: (json['tool_name'] ?? '').toString(),
      toolArgsHash: (json['tool_args_hash'] ?? '').toString(),
      status: (json['status'] ?? 'pending').toString(),
      summary: (json['summary'] ?? json['args_preview'] ?? '').toString(),
      reason: (json['reason'] ?? '').toString(),
      toolArgs: parsedArgs,
      createdAt: (json['created_at'] ?? '').toString(),
      expiresAt: (json['expires_at'] ?? '').toString(),
      resolvedAt: (json['resolved_at'] ?? '').toString(),
      decidedBy: (json['decided_by'] ?? '').toString(),
    );
  }
}

class ClockItem {
  const ClockItem({
    required this.id,
    required this.kind,
    required this.title,
    required this.spokenMessage,
    required this.scheduleKind,
    required this.status,
    this.cronExpr,
    this.runAt,
    this.nextRunAt,
    this.timezone = 'Asia/Kolkata',
  });

  final String id;
  final String kind; // alarm | timer | reminder
  final String title;
  final String spokenMessage;
  final String scheduleKind; // once | cron
  final String status;
  final String? cronExpr;
  final String? runAt;
  final String? nextRunAt;
  final String timezone;

  bool get isActive => status == 'active';
  bool get isAlarm => kind == 'alarm';
  bool get isTimer => kind == 'timer';

  factory ClockItem.fromJson(Map<String, dynamic> json) {
    return ClockItem(
      id: (json['id'] ?? '').toString(),
      kind: (json['kind'] ?? 'reminder').toString(),
      title: (json['title'] ?? '').toString(),
      spokenMessage: (json['spoken_message'] ?? '').toString(),
      scheduleKind: (json['schedule_kind'] ?? 'once').toString(),
      status: (json['status'] ?? 'active').toString(),
      cronExpr: json['cron_expr']?.toString(),
      runAt: json['run_at']?.toString(),
      nextRunAt: json['next_run_at']?.toString(),
      timezone: (json['timezone'] ?? 'Asia/Kolkata').toString(),
    );
  }
}

class ScheduleItem {
  const ScheduleItem({
    required this.id,
    required this.title,
    required this.scheduleKind,
    required this.status,
    required this.promptOrMessage,
    this.actionMode = 'deterministic_notify',
    this.targetAgentId = '',
    this.cronExpr,
    this.runAt,
    this.nextRunAt,
  });

  final String id;
  final String title;
  final String scheduleKind;
  final String status;
  final String promptOrMessage;
  final String actionMode;
  final String targetAgentId;
  final String? cronExpr;
  final String? runAt;
  final String? nextRunAt;

  bool get isActive => status == 'active';

  factory ScheduleItem.fromJson(Map<String, dynamic> json) {
    return ScheduleItem(
      id: (json['id'] ?? '').toString(),
      title: (json['title'] ?? '').toString(),
      scheduleKind: (json['schedule_kind'] ?? 'once').toString(),
      status: (json['status'] ?? 'active').toString(),
      promptOrMessage: (json['prompt_or_message'] ?? '').toString(),
      actionMode: (json['action_mode'] ?? 'deterministic_notify').toString(),
      targetAgentId: (json['target_agent_id'] ?? '').toString(),
      cronExpr: json['cron_expr']?.toString(),
      runAt: json['run_at']?.toString(),
      nextRunAt: json['next_run_at']?.toString(),
    );
  }
}

class ChatSessionSummary {
  const ChatSessionSummary({
    required this.id,
    required this.title,
    this.updatedAt = '',
    this.messageCount = 0,
  });

  final String id;
  final String title;
  final String updatedAt;
  final int messageCount;

  factory ChatSessionSummary.fromJson(Map<String, dynamic> json) {
    final rawTitle = (json['title'] ?? json['preview'] ?? '').toString().trim();
    return ChatSessionSummary(
      id: (json['id'] ?? json['session_id'] ?? '').toString(),
      title: rawTitle.isNotEmpty ? rawTitle : 'Untitled chat',
      updatedAt: (json['updated_at'] ?? json['created_at'] ?? '').toString(),
      messageCount: (json['message_count'] as num?)?.toInt() ?? 0,
    );
  }
}

class ChatMessageItem {
  const ChatMessageItem({
    required this.id,
    required this.role,
    required this.content,
    this.createdAt = '',
    this.streaming = false,
    this.ttftSec,
    this.tokens,
    this.promptTokens,
    this.tokensExact = false,
    this.tokensPerSec,
  });

  final String id;
  final String role;
  final String content;
  final String createdAt;
  final bool streaming;
  final double? ttftSec;
  final int? tokens;
  final int? promptTokens;
  final bool tokensExact;
  final double? tokensPerSec;

  ChatMessageItem copyWith({
    String? content,
    bool? streaming,
    double? ttftSec,
    int? tokens,
    int? promptTokens,
    bool? tokensExact,
    double? tokensPerSec,
  }) {
    return ChatMessageItem(
      id: id,
      role: role,
      content: content ?? this.content,
      createdAt: createdAt,
      streaming: streaming ?? this.streaming,
      ttftSec: ttftSec ?? this.ttftSec,
      tokens: tokens ?? this.tokens,
      promptTokens: promptTokens ?? this.promptTokens,
      tokensExact: tokensExact ?? this.tokensExact,
      tokensPerSec: tokensPerSec ?? this.tokensPerSec,
    );
  }

  factory ChatMessageItem.fromJson(Map<String, dynamic> json) {
    return ChatMessageItem(
      id: (json['id'] ?? '').toString(),
      role: (json['role'] ?? 'assistant').toString(),
      content: (json['content'] ?? '').toString(),
      createdAt: (json['created_at'] ?? '').toString(),
    );
  }
}

class LlmEndpointItem {
  const LlmEndpointItem({
    required this.id,
    required this.displayName,
    required this.providerType,
    this.defaultModel,
  });

  final String id;
  final String displayName;
  final String providerType;
  final String? defaultModel;

  factory LlmEndpointItem.fromJson(Map<String, dynamic> json) {
    return LlmEndpointItem(
      id: (json['id'] ?? '').toString(),
      displayName: (json['display_name'] ?? json['id'] ?? '').toString(),
      providerType: (json['provider_type'] ?? 'openai_compatible').toString(),
      defaultModel: json['default_model']?.toString(),
    );
  }
}

class MemoryDocumentSummary {
  const MemoryDocumentSummary({
    required this.docId,
    required this.relPath,
    required this.title,
    required this.scope,
    required this.contentHash,
    this.ownerId = 'system',
  });

  final String docId;
  final String relPath;
  final String title;
  final String scope;
  final String ownerId;
  final String contentHash;

  factory MemoryDocumentSummary.fromJson(Map<String, dynamic> json) {
    return MemoryDocumentSummary(
      docId: (json['doc_id'] ?? '').toString(),
      relPath: (json['rel_path'] ?? '').toString(),
      title: (json['title'] ?? json['rel_path'] ?? '').toString(),
      scope: (json['scope'] ?? 'global').toString(),
      ownerId: (json['owner_id'] ?? 'system').toString(),
      contentHash: (json['content_hash'] ?? '').toString(),
    );
  }
}

class MemoryDocumentDetail {
  const MemoryDocumentDetail({
    required this.docId,
    required this.relPath,
    required this.content,
    required this.contentHash,
    this.title = '',
    this.scope = 'global',
    this.ownerId = 'system',
    this.tags = const [],
  });

  final String docId;
  final String relPath;
  final String title;
  final String scope;
  final String ownerId;
  final String content;
  final List<String> tags;
  final String contentHash;

  factory MemoryDocumentDetail.fromJson(Map<String, dynamic> json) {
    final rawTags = json['tags'] as List<dynamic>? ?? const [];
    return MemoryDocumentDetail(
      docId: (json['doc_id'] ?? '').toString(),
      relPath: (json['rel_path'] ?? '').toString(),
      title: (json['title'] ?? json['rel_path'] ?? '').toString(),
      scope: (json['scope'] ?? 'global').toString(),
      ownerId: (json['owner_id'] ?? 'system').toString(),
      content: (json['body'] ?? json['content'] ?? '').toString(),
      tags: rawTags.map((e) => e.toString()).toList(),
      contentHash: (json['content_hash'] ?? '').toString(),
    );
  }
}

class BootstrapSnapshot {
  const BootstrapSnapshot({
    required this.agents,
    required this.pendingApprovals,
    required this.latestEventId,
    this.unreadAttentionCount = 0,
    this.maintenanceStatus = 'clean',
    this.user,
  });

  final List<AgentSummary> agents;
  final List<ApprovalItem> pendingApprovals;
  final int latestEventId;
  final int unreadAttentionCount;
  final String maintenanceStatus;
  final UserInfo? user;

  factory BootstrapSnapshot.fromJson(Map<String, dynamic> json) {
    final rawAgents = (json['agents'] as List<dynamic>? ?? const []);
    final rawApprovals = (json['pending_approvals'] as List<dynamic>? ?? const []);
    final rawUser = json['user'] as Map<String, dynamic>?;
    final rawMaint = json['maintenance'] as Map<String, dynamic>?;
    final rawDrift = rawMaint?['mcp_drift'] as Map<String, dynamic>?;
    String maintStatus = 'clean';
    if (rawDrift != null) {
      final interval = (rawDrift['interval_sec'] as num?)?.toInt() ?? 0;
      final errs = rawDrift['last_errors'] as List<dynamic>? ?? const [];
      final drifted = (rawDrift['last_drifted'] as num?)?.toInt() ?? 0;
      final lastRun = rawDrift['last_run_at'];
      if (interval <= 0) {
        maintStatus = 'off';
      } else if (errs.isNotEmpty) {
        maintStatus = 'error';
      } else if (drifted > 0) {
        maintStatus = 'drifted';
      } else if (lastRun == null) {
        maintStatus = 'pending';
      }
    }
    return BootstrapSnapshot(
      agents: rawAgents
          .whereType<Map<String, dynamic>>()
          .map(AgentSummary.fromJson)
          .toList(),
      pendingApprovals: rawApprovals
          .whereType<Map<String, dynamic>>()
          .map(ApprovalItem.fromJson)
          .toList(),
      latestEventId: (json['latest_event_id'] as num?)?.toInt() ?? 0,
      unreadAttentionCount: (json['unread_attention_count'] as num?)?.toInt() ?? 0,
      maintenanceStatus: maintStatus,
      user: rawUser != null ? UserInfo.fromJson(rawUser) : null,
    );
  }
}

class AttentionItem {
  const AttentionItem({
    required this.id,
    required this.sourceType,
    required this.sourceId,
    required this.sourceName,
    required this.title,
    required this.summary,
    this.detailsMd = '',
    this.detailsHtml = '',
    this.severity = 'info',
    this.status = 'unread',
    this.pinned = false,
    this.queriedBots = const [],
    this.createdAt = '',
    this.readAt,
  });

  final String id;
  final String sourceType;
  final String sourceId;
  final String sourceName;
  final String title;
  final String summary;
  final String detailsMd;
  final String detailsHtml;
  final String severity;
  final String status;
  final bool pinned;
  final List<String> queriedBots;
  final String createdAt;
  final String? readAt;

  bool get isUnread => status == 'unread';

  factory AttentionItem.fromJson(Map<String, dynamic> json) {
    final meta = json['metadata'] is Map ? json['metadata'] as Map : const {};
    final rawBots = meta['queried_bots'] is List ? meta['queried_bots'] as List : const [];
    return AttentionItem(
      id: (json['id'] ?? '').toString(),
      sourceType: (json['source_type'] ?? 'agent').toString(),
      sourceId: (json['source_id'] ?? '').toString(),
      sourceName: (json['source_name'] ?? json['source_id'] ?? '').toString(),
      title: (json['title'] ?? '').toString(),
      summary: (json['summary'] ?? '').toString(),
      detailsMd: (json['details_md'] ?? '').toString(),
      detailsHtml: (json['details_html'] ?? '').toString(),
      severity: (json['severity'] ?? 'info').toString(),
      status: (json['status'] ?? 'unread').toString(),
      pinned: json['pinned'] == true || json['pinned'] == 1,
      queriedBots: rawBots.map((e) => e.toString()).toList(),
      createdAt: (json['created_at'] ?? '').toString(),
      readAt: json['read_at']?.toString(),
    );
  }
}

class AttentionListResponse {
  const AttentionListResponse({
    required this.items,
    required this.unreadCount,
  });

  final List<AttentionItem> items;
  final int unreadCount;
}
