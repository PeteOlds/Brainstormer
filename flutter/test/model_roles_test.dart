import 'dart:convert';

import 'package:brainstormer/core/network/api_client.dart';
import 'package:brainstormer/core/network/auth_store.dart';
import 'package:brainstormer/features/ideas/ideas_repository.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class _Store extends AuthStore {
  _Store() : super(storage: _FakeStorage());
  final _data = <String, String>{};

  @override
  Future<String?> readAccessToken() async => _data['a'] ?? 'token';

  @override
  Future<String?> readRefreshToken() async => _data['r'];

  @override
  Future<String?> readInstanceId() async => 'inst';

  @override
  Future<void> saveTokens(String access, String refresh) async {}

  @override
  Future<void> clear() async {}
}

class _FakeStorage implements FlutterSecureStorage {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  test(
    'runAction sends per-run provider/model overrides when chosen',
    () async {
      final bodies = <Map<String, dynamic>>[];
      final repo = IdeasRepository(
        api: ApiClient(
          baseUrl: 'http://x',
          store: _Store(),
          httpClient: MockClient((request) async {
            bodies.add(jsonDecode(request.body) as Map<String, dynamic>);
            return http.Response(
              jsonEncode({
                'success': true,
                'data': {'action_type': 'BUILD_CODE'},
              }),
              202,
              headers: {'content-type': 'application/json'},
            );
          }),
        ),
      );

      await repo.runAction(
        'idea-1',
        'BUILD_CODE',
        providerOverride: 'openai',
        modelOverride: 'gpt-4o',
      );
      expect(bodies.last['action_type'], 'BUILD_CODE');
      expect(bodies.last['provider_override'], 'openai');
      expect(bodies.last['model_override'], 'gpt-4o');

      // Default choice sends no overrides so the instance model role wins.
      await repo.runAction('idea-1', 'BUILD_CODE');
      expect(bodies.last.containsKey('provider_override'), isFalse);
      expect(bodies.last.containsKey('model_override'), isFalse);
    },
  );
}
