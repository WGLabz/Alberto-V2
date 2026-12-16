# Briefing Minion Skills & OOB Tools

- `format_briefing_html`: Convert raw Scout/alert Markdown findings into clean, semantic, sanitized HTML (`details_html`) themed for Alberto Light & Dark modes.
- `publish_attention_item`: Persist formatted briefings into `attention_items` (`automation.db`), auto-prune stale unpinned items (>30 days), and broadcast `attention.created` over WebSocket.
- `send_push_alert`: Relay Attention Hub alerts to the WebSocket Notification Engine (and optional FCM) with deep-link `attention_id` metadata, respecting Quiet Hours for non-urgent items.
- `analyze_scout_prompt`: Review a draft Scout's prompts, schedule, and thinking mode against the live connected specialist roster, flagging missing bots or vague criteria and returning 1-click rectified prompt suggestions.
