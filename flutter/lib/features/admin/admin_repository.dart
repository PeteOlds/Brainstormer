import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/network/api_client.dart';
import '../../core/providers.dart';

/// Admin surface: stats, prompt health, activity, users, settings.
class AdminRepository {
  AdminRepository({required this.api});

  final ApiClient api;

  Future<Map<String, dynamic>> people() async {
    final data = await api.get('/api/v1/admin/people');
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> resetMemberPassword(
    String instanceId,
    String memberId,
  ) async {
    final data = await api.post(
      '/api/v1/instances/$instanceId/members/$memberId/reset-password',
    );
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> stats() async {
    final data = await api.get('/api/v1/admin/stats');
    return (data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> health() async {
    final data = await api.get('/api/ready');
    return (data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> activity({
    int page = 1,
    String runStatus = '',
    String model = '',
    String jobType = 'all',
    int days = 30,
    String? promptId,
    String ideaNumber = '',
  }) async {
    final query = <String, String>{
      'page': '$page',
      'limit': '20',
      'days': '$days',
      'job_type': jobType,
    };
    if (runStatus.isNotEmpty) query['run_status'] = runStatus;
    if (model.isNotEmpty) query['model'] = model;
    if (promptId != null && promptId.isNotEmpty) query['prompt_id'] = promptId;
    if (ideaNumber.isNotEmpty) query['idea_number'] = ideaNumber;
    final data = await api.get('/api/v1/admin/activity/stats', query: query);
    return (data as Map<String, dynamic>);
  }

  /// One prompt's dashboard: idea pipeline, run outcomes, timings, trends.
  Future<Map<String, dynamic>> promptStats(
    String promptId, {
    int days = 30,
  }) async {
    final data = await api.get(
      '/api/v1/admin/prompts/$promptId/stats',
      query: {'days': '$days'},
    );
    return (data as Map<String, dynamic>);
  }

  Future<List<Map<String, dynamic>>> instances() async {
    final data = await api.get('/api/v1/instances');
    final list = (data as Map<String, dynamic>)['instances'] as List? ?? [];
    return [for (final e in list) Map<String, dynamic>.from(e as Map)];
  }

  Future<Map<String, dynamic>> createInstance(int number, String name) async {
    final data = await api.post(
      '/api/v1/instances',
      body: {'number': number, 'name': name},
    );
    return Map<String, dynamic>.from(
      (data as Map<String, dynamic>)['instance'] as Map,
    );
  }

  Future<void> updateInstance(String id, Map<String, dynamic> body) async {
    await api.patch('/api/v1/instances/$id', body: body);
  }

  Future<Map<String, dynamic>> instanceEntitlements(String id) async {
    final data = await api.get('/api/v1/instances/$id/entitlements');
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<void> setEntitlement(
    String id,
    String key,
    bool granted,
    Map<String, dynamic> limits,
  ) async {
    await api.put(
      '/api/v1/instances/$id/entitlements',
      body: {'key': key, 'granted': granted, 'limits': limits},
    );
  }

  Future<Map<String, dynamic>> instance(String instanceId) async {
    final data = await api.get('/api/v1/instances/$instanceId');
    return (data as Map<String, dynamic>)['instance'] as Map<String, dynamic>;
  }

  Future<List<Map<String, dynamic>>> promptHealth() async {
    final data = await api.get('/api/v1/admin/prompts/health');
    final list = ((data as Map<String, dynamic>)['prompts'] as List? ?? []);
    return [
      for (final e in list) (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }

  Future<Map<String, dynamic>> settings() async {
    final data = await api.get('/api/v1/admin/settings');
    return (data as Map<String, dynamic>);
  }

  Future<void> updateAiConnections(Map<String, dynamic> value) async {
    await api.patch('/api/v1/admin/settings/ai_connections', body: value);
  }

  Future<List<Map<String, dynamic>>> aiConfigs(String instanceId) async {
    final data = await api.get('/api/v1/instances/$instanceId/ai-configs');
    final list = ((data as Map<String, dynamic>)['configs'] as List? ?? []);
    return [
      for (final e in list) (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }

  Future<void> saveAiConfig(
    String instanceId,
    Map<String, dynamic> body,
  ) async {
    await api.put('/api/v1/instances/$instanceId/ai-configs', body: body);
  }

  Future<List<Map<String, dynamic>>> internalPrompts() async {
    final data = await api.get('/api/v1/admin/internal-prompts');
    final list = ((data as Map<String, dynamic>)['prompts'] as List? ?? []);
    return [
      for (final e in list) (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }

  Future<void> saveInternalPrompt(String key, String body) async {
    await api.put('/api/v1/admin/internal-prompts/$key', body: {'body': body});
  }

  Future<void> resetInternalPrompt(String key) async {
    await api.delete('/api/v1/admin/internal-prompts/$key');
  }

  /// Per-stage AI defaults. Stages without a row inherit provider settings.
  Future<void> applyAutonomousDefaults(String instanceId) async {
    await api.put('/api/v1/instances/$instanceId/stage-config/autonomous');
  }

  Future<List<Map<String, dynamic>>> stageConfigs(String instanceId) async {
    final data = await api.get('/api/v1/instances/$instanceId/stage-config');
    final list = ((data as Map<String, dynamic>)['stages'] as List? ?? []);
    return [
      for (final e in list) (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }

  Future<void> saveStageConfig(
    String instanceId,
    Map<String, dynamic> body,
  ) async {
    await api.put(
      '/api/v1/instances/$instanceId/stage-config',
      body: body,
      invalidatePrefix: '/api/v1/instances/$instanceId/stage-config',
    );
  }

  /// Per-role default models (REQ.134): code, analysis, chat, utility.
  Future<List<Map<String, dynamic>>> modelRoles(String instanceId) async {
    final data = await api.get('/api/v1/instances/$instanceId/model-roles');
    final list = ((data as Map<String, dynamic>)['roles'] as List? ?? []);
    return [
      for (final e in list) (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }

  Future<void> saveModelRole(
    String instanceId,
    Map<String, dynamic> body,
  ) async {
    await api.put(
      '/api/v1/instances/$instanceId/model-roles',
      body: body,
      invalidatePrefix: '/api/v1/instances/$instanceId/model-roles',
    );
  }

  /// Skills and guideline files available for stage defaults.
  Future<Map<String, List<Map<String, dynamic>>>> discovery() async {
    final data = await api.get('/api/v1/discovery');
    final map = data as Map<String, dynamic>;
    List<Map<String, dynamic>> rows(String key) => [
      for (final e in (map[key] as List? ?? []))
        if (e is Map) e.map((k, v) => MapEntry(k.toString(), v)),
    ];
    return {'skills': rows('skills'), 'guidelines': rows('guidelines')};
  }

  Future<Map<String, dynamic>> spend(String instanceId) async {
    final data = await api.get('/api/v1/instances/$instanceId/spend');
    return (data as Map<String, dynamic>);
  }

  Future<List<Map<String, dynamic>>> oauthConfigs(String instanceId) async {
    final data = await api.get('/api/v1/instances/$instanceId/oauth');
    final list = ((data as Map<String, dynamic>)['configs'] as List? ?? []);
    return [
      for (final e in list) (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }

  Future<void> saveOauthConfig(
    String instanceId,
    Map<String, dynamic> body,
  ) async {
    await api.put('/api/v1/instances/$instanceId/oauth', body: body);
  }

  /// Start one social login attempt and return the provider authorisation
  /// URL. The backend answers with the PKCE-bound Google (etc.) auth URL; the
  /// caller opens it in the external browser.
  Future<String> oauthStartUrl(String provider, String instanceId) async {
    final data = await api.get(
      '/api/v1/oauth/$provider/start',
      query: {'instance_id': instanceId},
    );
    final map = data as Map<String, dynamic>;
    return (map['auth_url'] ?? '').toString();
  }

  Future<List<Map<String, dynamic>>> members(String instanceId) async {
    final data = await api.get('/api/v1/instances/$instanceId/members');
    final list = ((data as Map<String, dynamic>)['members'] as List? ?? []);
    return [
      for (final e in list) (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }

  /// Backup & restore overview. Site admins see site-wide data; instance
  /// admins see the instances they administer.
  Future<Map<String, dynamic>> backupOverview() async {
    final data = await api.get('/api/v1/admin/backup');
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> runSiteBackup() async {
    final data = await api.post('/api/v1/admin/backup/site/run');
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> updateBackupSettings({
    required bool siteBackupAutomated,
  }) async {
    final data = await api.put(
      '/api/v1/admin/backup/settings',
      body: {'site_backup_automated': siteBackupAutomated},
    );
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> verifySiteBackup({
    required List<int> bytes,
    required String filename,
  }) async {
    return Map<String, dynamic>.from(
      await api.postMultipart(
        '/api/v1/admin/backup/site/verify',
        bytes: bytes,
        filename: filename,
      ),
    );
  }

  Future<Map<String, dynamic>> restoreSiteBackup({
    required List<int> bytes,
    required String filename,
    required String confirm,
  }) async {
    return Map<String, dynamic>.from(
      await api.postMultipart(
        '/api/v1/admin/backup/site/restore',
        bytes: bytes,
        filename: filename,
        confirm: confirm,
      ),
    );
  }

  Future<Map<String, dynamic>> verifyInstanceBackup(
    String instanceId, {
    required List<int> bytes,
    required String filename,
  }) async {
    return Map<String, dynamic>.from(
      await api.postMultipart(
        '/api/v1/instances/$instanceId/backup/verify',
        bytes: bytes,
        filename: filename,
      ),
    );
  }

  Future<Map<String, dynamic>> restoreInstanceBackup(
    String instanceId, {
    required List<int> bytes,
    required String filename,
    required String confirm,
  }) async {
    return Map<String, dynamic>.from(
      await api.postMultipart(
        '/api/v1/instances/$instanceId/backup/restore',
        bytes: bytes,
        filename: filename,
        confirm: confirm,
      ),
    );
  }

  Future<List<int>> downloadSiteBackup() async =>
      api.download('/api/v1/admin/backup/site/download');

  Future<List<int>> downloadBackupFile(String name) async =>
      api.download('/api/v1/admin/backup/files/$name');
}

final adminRepositoryProvider = Provider<AdminRepository>(
  (ref) => AdminRepository(api: ref.watch(apiClientProvider)),
);

final adminStatsProvider = FutureProvider.autoDispose<Map<String, dynamic>>(
  (ref) async => ref.watch(adminRepositoryProvider).stats(),
);

final adminHealthProvider = FutureProvider.autoDispose<Map<String, dynamic>>(
  (ref) async => ref.watch(adminRepositoryProvider).health(),
);

final adminActivityProvider = FutureProvider.autoDispose<Map<String, dynamic>>(
  (ref) async => ref.watch(adminRepositoryProvider).activity(),
);
