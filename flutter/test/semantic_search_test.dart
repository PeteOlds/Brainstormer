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
  test('semanticSearch parses mixed idea and artefact hits', () async {
    final repo = IdeasRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: _Store(),
        httpClient: MockClient((_) async => http.Response(
              jsonEncode({
                'success': true,
                'data': {
                  'hits': [
                    {
                      'kind': 'idea',
                      'idea_id': 'i1',
                      'reference_code': 'IDEA-1',
                      'title': 'One',
                      'score': 0.9,
                    },
                    {
                      'kind': 'DESIGN_DOC',
                      'idea_id': 'i2',
                      'reference_code': 'IDEA-2',
                      'title': 'Two',
                      'score': 0.8,
                    },
                  ]
                }
              }),
              200,
              headers: {'content-type': 'application/json'},
            )),
      ),
    );
    final hits = await repo.semanticSearch('dashboard');
    expect(hits.length, 2);
    expect(hits.last['kind'], 'DESIGN_DOC');
  });
}
