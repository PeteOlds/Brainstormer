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
  test('REQ.139: repairFailingTests posts to the repair endpoint', () async {
    final urls = <String>[];
    final repo = IdeasRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: _Store(),
        httpClient: MockClient((request) async {
          urls.add(request.url.toString());
          return http.Response(
            jsonEncode({
              'success': true,
              'data': {'run_id': 'r1', 'job_id': 'j1'},
            }),
            202,
            headers: {'content-type': 'application/json'},
          );
        }),
      ),
    );

    final data = await repo.repairFailingTests('idea-1');
    expect(urls.single, contains('/api/v1/ideas/idea-1/tests/repair'));
    expect(data['run_id'], 'r1');
  });
}
