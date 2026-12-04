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
  'spend': <String, dynamic>{},
  'discovery': <String, List<Map<String, dynamic>>>{},
};

class _FakeAdminRepository extends AdminRepository {
  _FakeAdminRepository({required super.api});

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
}

Widget _settingsApp() {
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
        (ref) => _FakeAdminRepository(api: client),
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
}
