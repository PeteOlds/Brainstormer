class PromptSummary {
  PromptSummary({
    required this.id,
    required this.title,
    this.modelName = '',
    this.provider = 'ollama',
    this.isActive = true,
    this.intervalMinutes,
    this.nextRunAt,
    // REQ.148: lifetime run totals from PromptConfig.run_stats().
    this.runCount = 0,
    this.failureCount = 0,
    this.pendingRun = false,
    this.lastRunStatus,
    // 7-day DROP ratio from /admin/prompts/health (admin only).
    this.discardPct,
  });

  final String id;
  final String title;
  final String modelName;
  final String provider;
  final bool isActive;
  final int? intervalMinutes;
  final String? nextRunAt;
  final int runCount;
  final int failureCount;
  final bool pendingRun;
  final String? lastRunStatus;
  final num? discardPct;

  factory PromptSummary.fromJson(Map<String, dynamic> json) {
    final stats = json['run_stats'];
    final runStats = stats is Map
        ? stats.map((k, v) => MapEntry(k.toString(), v))
        : const <String, dynamic>{};
    return PromptSummary(
      id: json['id'].toString(),
      title: (json['title'] ?? '').toString(),
      modelName: (json['model_name'] ?? '').toString(),
      provider: (json['provider'] ?? 'ollama').toString(),
      isActive: json['is_active'] as bool? ?? true,
      intervalMinutes: (json['interval_minutes'] as num?)?.toInt(),
      nextRunAt: json['next_run_at']?.toString(),
      runCount: (runStats['run_count'] as num?)?.toInt() ?? 0,
      failureCount: (runStats['failure_count'] as num?)?.toInt() ?? 0,
      pendingRun: runStats['pending_run'] as bool? ?? false,
      lastRunStatus: runStats['last_run_status']?.toString(),
    );
  }

  PromptSummary withDiscardPct(num? pct) => PromptSummary(
        id: id,
        title: title,
        modelName: modelName,
        provider: provider,
        isActive: isActive,
        intervalMinutes: intervalMinutes,
        nextRunAt: nextRunAt,
        runCount: runCount,
        failureCount: failureCount,
        pendingRun: pendingRun,
        lastRunStatus: lastRunStatus,
        discardPct: pct,
      );
}

/// Server-side pagination envelope from GET /api/v1/prompts.
class PromptListPage {
  const PromptListPage({
    required this.items,
    required this.total,
    required this.page,
    required this.pages,
  });

  final List<PromptSummary> items;
  final int total;
  final int page;
  final int pages;
}
