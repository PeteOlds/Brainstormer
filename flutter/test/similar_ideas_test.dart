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
  test('similarToText posts text and parses matches', () async {
    final calls = <String>[];
    final repo = IdeasRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: _Store(),
        httpClient: MockClient((request) async {
          calls.add(request.url.path);
          return http.Response(
            jsonEncode({
              'success': true,
              'data': {
                'ideas': [
                  {
                    'idea_id': 'abc',
                    'reference_code': 'IDEA-1',
                    'title': 'Old',
                    'similarity_score': 0.93,
                  }
                ]
              }
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }),
      ),
    );

    final rows = await repo.similarToText('a new idea');
    expect(calls.single, '/api/v1/ideas/similar');
    expect(rows.single['reference_code'], 'IDEA-1');
  });
}
