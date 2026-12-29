import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/auth_helpers.dart';
import '../../core/network/api_client.dart';
import '../../core/providers.dart';
import 'prompt_models.dart';

class PromptsRepository {
  PromptsRepository({required this.api});

  final ApiClient api;

  /// REQ.148: filters and pagination stay server-side (total/page/pages).
  Future<PromptListPage> list({
    String q = '',
    bool? isActive,
    int page = 1,
  }) async {
    final query = <String, String>{'limit': '50', 'page': '$page'};
    final keyword = q.trim();
    if (keyword.isNotEmpty) query['q'] = keyword;
    if (isActive != null) query['is_active'] = isActive.toString();
    final data =
        await api.get('/api/v1/prompts', query: query) as Map<String, dynamic>;
    final list = data['prompts'] as List? ?? const [];
    return PromptListPage(
      items: [
        for (final e in list)
          PromptSummary.fromJson(e as Map<String, dynamic>),
      ],
      total: (data['total'] as num?)?.toInt() ?? list.length,
      page: (data['page'] as num?)?.toInt() ?? page,
      pages: (data['pages'] as num?)?.toInt() ?? 1,
    );
  }

  /// One batched admin request for 7-day discard percentages (no N+1).
  Future<Map<String, num>> discardPctByPrompt() async {
    final data = await api.get('/api/v1/admin/prompts/health')
        as Map<String, dynamic>;
    final list = data['prompts'] as List? ?? const [];
    return {
      for (final e in list)
        if (e is Map && e['id'] != null && e['discard_pct'] != null)
          e['id'].toString(): (e['discard_pct'] as num),
    };
  }

  Future<List<String>> ollamaModels() async {
    final data = await api.get('/api/v1/ollama/models');
    final list = ((data as Map<String, dynamic>)['models'] as List? ?? []);
    return [
      for (final e in list)
        (e is Map ? (e['name'] ?? e['model'] ?? e).toString() : e.toString()),
    ];
  }

  Future<List<String>> providerModels(String provider) async {
    final data = await api.get(
      '/api/v1/ollama/models',
      query: {'provider': provider},
    );
    final list = ((data as Map<String, dynamic>)['models'] as List? ?? []);
    return [for (final e in list) e.toString()];
  }

  /// One prompt with its body and generation settings (admin fields only).
  Future<Map<String, dynamic>> get(String id) async {
    final data = await api.get('/api/v1/prompts/$id');
    return data as Map<String, dynamic>;
  }

  Future<void> save({
    String? id,
    required String title,
    required String body,
    required int intervalMinutes,
    required String modelName,
    required String provider,
    required bool isActive,
    double? temperature,
    double? topP,
    double? repeatPenalty,
    int? numPredict,
    int? seed,
    String? keepAlive,
    String? cronExpression,
    String? slackChannel,
  }) async {
    final payload = <String, dynamic>{
      'title': title,
      'prompt_body': body,
      'interval_minutes': intervalMinutes,
      'model_name': modelName,
      'provider': provider,
      'is_active': isActive,
    };
    if (temperature != null) payload['temperature'] = temperature;
    if (topP != null) payload['top_p'] = topP;
    if (repeatPenalty != null) payload['repeat_penalty'] = repeatPenalty;
    if (numPredict != null) payload['num_predict'] = numPredict;
    if (seed != null) payload['seed'] = seed;
    if (keepAlive != null && keepAlive.isNotEmpty) {
      payload['keep_alive'] = keepAlive;
    }
    if (cronExpression != null && cronExpression.isNotEmpty) {
      payload['cron_expression'] = cronExpression;
    }
    if (slackChannel != null && slackChannel.isNotEmpty) {
      payload['slack_channel'] = slackChannel;
    }
    if (id == null) {
      await api.post('/api/v1/prompts', body: payload);
    } else {
      await api.patch('/api/v1/prompts/$id', body: payload);
    }
  }

  Future<void> runNow(String id, {int count = 1}) async {
    await api.post('/api/v1/prompts/$id/run-now', body: {'count': count});
  }

  Future<void> remove(String id) async {
    await api.delete('/api/v1/prompts/$id');
  }
}

final promptsRepositoryProvider = Provider<PromptsRepository>(
  (ref) => PromptsRepository(api: ref.watch(apiClientProvider)),
);

class PromptsFilter {
  const PromptsFilter({this.q = '', this.isActive, this.page = 1});

  final String q;
  final bool? isActive;
  final int page;

  PromptsFilter copyWith({
    String? q,
    bool? isActive,
    bool clearActive = false,
    int? page,
  }) =>
      PromptsFilter(
        q: q ?? this.q,
        isActive: clearActive ? null : (isActive ?? this.isActive),
        page: page ?? this.page,
      );
}

final promptsFilterProvider =
    StateProvider<PromptsFilter>((ref) => const PromptsFilter());

final promptsListProvider = FutureProvider.autoDispose<PromptListPage>((ref) {
  final filter = ref.watch(promptsFilterProvider);
  return ref.watch(promptsRepositoryProvider).list(
        q: filter.q,
        isActive: filter.isActive,
        page: filter.page,
      );
});

/// Batched 7-day discard percentages for admins; empty for everyone else.
final promptsHealthProvider =
    FutureProvider.autoDispose<Map<String, num>>((ref) async {
  final user = ref.watch(currentUserProvider);
  if (!currentUserIsAdmin(user)) return const <String, num>{};
  try {
    return await ref.watch(promptsRepositoryProvider).discardPctByPrompt();
  } catch (_) {
    return const <String, num>{};
  }
});
