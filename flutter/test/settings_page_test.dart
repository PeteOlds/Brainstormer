import 'dart:convert';

import 'package:brainstormer/core/network/api_client.dart';
import 'package:brainstormer/core/providers.dart';
import 'package:brainstormer/features/admin/admin_repository.dart';
import 'package:brainstormer/features/settings/settings_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'api_envelope_test.dart' show FakeAuthStore;

http.Response _ok(Object data) => http.Response(
  jsonEncode({'success': true, 'data': data}),
  200,
  headers: {'content-type': 'application/json'},
);

Map<String, dynamic> _emptyBundle() => {
  'configs': <Map<String, dynamic>>[],
  'stages': <Map<String, dynamic>>[],
  'model_roles': <Map<String, dynamic>>[
    {
      'role': 'code',
      'provider': 'ollama',
      'model_name': 'qwen2.5-coder:14b',
      'fallback_model': 'qwen2.5-coder:7b-instruct',
    },
    {'role': 'analysis'},
    {'role': 'chat'},
    {'role': 'utility'},
  ],
  'spend': <String, dynamic>{},
  'discovery': <String, List<Map<String, dynamic>>>{},
};

class _FakeAdminRepository extends AdminRepository {
  _FakeAdminRepository({required super.api});

  final List<String> startCalls = <String>[];
  final List<String> startUrls = <String>[];
  final List<Map<String, dynamic>> savedRoles = <Map<String, dynamic>>[];

  @override
  Future<void> saveModelRole(
    String instanceId,
    Map<String, dynamic> body,
  ) async {
    savedRoles.add(body);
  }

  @override
  Future<List<Map<String, dynamic>>> oauthConfigs(String instanceId) async => [
    {
      'id': 'oa-1',
      'instance_id': instanceId,
      'provider_name': 'google',
      'client_id': 'client-abc',
      'has_secret': true,
      'created_at': null,
      'updated_at': null,
    },
  ];

  @override
  Future<String> oauthStartUrl(String provider, String instanceId) async {
    startCalls.add('$provider:$instanceId');
    const url =
        'https://accounts.google.com/o/oauth2/v2/auth?client_id=client-abc';
    startUrls.add(url);
    return url;
  }
}

Widget _settingsApp({AdminRepository? adminRepository}) {
  final client = ApiClient(
    baseUrl: 'http://x',
    store: FakeAuthStore(),
    httpClient: MockClient((request) async => _ok(<String, dynamic>{})),
  );
  return ProviderScope(
    overrides: [
      apiClientProvider.overrideWithValue(client),
      authStoreProvider.overrideWithValue(FakeAuthStore()),
      currentInstanceProvider.overrideWith((ref) => 'inst-1'),
      settingsBundleProvider.overrideWith(
        (ref, instanceId) async => _emptyBundle(),
      ),
      adminRepositoryProvider.overrideWith(
        (ref) => adminRepository ?? _FakeAdminRepository(api: client),
      ),
    ],
    child: const MaterialApp(home: SettingsPage()),
  );
}

void main() {
  testWidgets(
    'connected accounts tab lists configured providers and offers connect',
    (tester) async {
      await tester.pumpWidget(_settingsApp());
      await tester.pumpAndSettle();

      expect(find.text('Brainstormer'), findsOneWidget);
      expect(find.text('AI providers'), findsOneWidget);
      expect(find.text('Connected accounts'), findsOneWidget);

      await tester.tap(find.text('Connected accounts'));
      await tester.pumpAndSettle();

      expect(find.text('Connect Google'), findsOneWidget);
    },
  );

  testWidgets('connect google starts the backend oauth flow', (tester) async {
    final repo = _FakeAdminRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: FakeAuthStore(),
        httpClient: MockClient((request) async => _ok(<String, dynamic>{})),
      ),
    );
    await tester.pumpWidget(_settingsApp(adminRepository: repo));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Connected accounts'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Connect Google'));
    // Explicit pumps: let the async start + open settle.
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(seconds: 1));

    expect(repo.startCalls, <String>['google:inst-1']);
    expect(repo.startUrls.single, contains('accounts.google.com'));
  });

  testWidgets('model roles section lists roles and saves provider/model', (
    tester,
  ) async {
    final repo = _FakeAdminRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: FakeAuthStore(),
        httpClient: MockClient((request) async => _ok(<String, dynamic>{})),
      ),
    );
    await tester.pumpWidget(_settingsApp(adminRepository: repo));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Phase defaults'));
    await tester.pumpAndSettle();

    expect(find.text('Model roles'), findsOneWidget);
    expect(find.byKey(const Key('model_role_card_code')), findsOneWidget);
    expect(find.textContaining('qwen2.5-coder:14b'), findsOneWidget);

    await tester.tap(find.byKey(const Key('model_role_card_code')));
    await tester.pumpAndSettle();
    // Switch the provider to openai (any configured provider allowed).
    await tester.tap(find.byKey(const Key('role_provider_field')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('openai').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('role_model_field')), 'gpt-4o');
    await tester.tap(find.byKey(const Key('role_save_button')));
    await tester.pumpAndSettle();
    expect(repo.savedRoles, isNotEmpty);
    final saved = repo.savedRoles.last;
    expect(saved['role'], 'code');
    expect(saved['provider'], 'openai');
    expect(saved['model_name'], 'gpt-4o');
  });
}
