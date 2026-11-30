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
  test('version diff and promote use the version endpoints', () async {
    final paths = <String>[];
    final repo = IdeasRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: _Store(),
        httpClient: MockClient((request) async {
          paths.add('${request.method} ${request.url.path}');
          return http.Response(
            jsonEncode({
              'success': true,
              'data': {'added': ['new.txt'], 'version': 3},
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }),
      ),
    );
    final diff = await repo.buildVersionDiff('idea-1', 1, 2);
    expect(diff['added'], ['new.txt']);
    final promoted = await repo.promoteBuildVersion('idea-1', 1);
    expect(promoted['version'], 3);
    expect(paths, [
      'GET /api/v1/ideas/idea-1/build-versions/diff',
      'POST /api/v1/ideas/idea-1/build-versions/1/promote',
    ]);
  });
}
