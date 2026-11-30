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
  @override
  Future<String?> readAccessToken() async => 'token';
  @override
  Future<String?> readRefreshToken() async => null;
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
  test('buildVerification exposes state and log tail', () async {
    final repo = IdeasRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: _Store(),
        httpClient: MockClient((_) async {
          return http.Response(
            jsonEncode({
              'success': true,
              'data': {
                'state': 'failed',
                'message': 'health check failed',
                'log_tail': 'line one',
                'version': 2,
              }
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }),
      ),
    );
    final data = await repo.buildVerification('idea-1');
    expect(data['state'], 'failed');
    expect(data['log_tail'], 'line one');
    expect(data['version'], 2);
  });
}
