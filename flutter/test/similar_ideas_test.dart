import 'dart:convert';

import 'package:brainstormer/core/network/api_client.dart';
import 'package:brainstormer/core/network/auth_store.dart';
import 'package:brainstormer/features/ideas/idea_detail_page.dart';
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
                    // Real API shape (Idea.to_dict): id/prompt_title/summary.
                    'id': 'abc',
                    'reference_code': 'IDEA-1',
                    'prompt_title': 'Old',
                    'summary': 'An earlier take on this.',
                    'similarity_score': 0.93,
                  },
                ],
              },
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

  test('similarIdeaHeading shows code, title and status (REQ.125)', () {
    expect(
      similarIdeaHeading({
        'id': 'abc',
        'reference_code': 'IDEA-1234',
        'prompt_title': 'Niche Software Development Ideas',
        'status': 'spark',
        'summary': 'CodePilot Navigator helps teams generate API docs',
        'similarity_score': 0.85,
      }),
      'IDEA-1234: Niche Software Development Ideas (SPARK)',
    );
    // No status -> plain heading.
    expect(
      similarIdeaHeading({'reference_code': 'IDEA-1', 'prompt_title': 'T'}),
      'IDEA-1: T',
    );
  });

  test('similarIdeaSubtitle shows Match % then summary (REQ.125)', () {
    expect(
      similarIdeaSubtitle({
        'summary': 'CodePilot Navigator helps teams generate API docs',
        'similarity_score': 0.85,
      }),
      'Match: 85%\nCodePilot Navigator helps teams generate API docs',
    );
    expect(similarIdeaSubtitle({'similarity_score': 0.9}), 'Match: 90%');
  });

  test('similarIdeasMessage hides raw ApiException details (BUG.161)', () {
    final text = similarIdeasMessage(
      ApiException(
        'This idea has no embedding yet. Try again later.',
        statusCode: 404,
      ),
    );
    expect(text, contains('not indexed yet'));
    expect(text, isNot(contains('ApiException')));
    expect(text, isNot(contains('404')));
    expect(
      similarIdeasMessage(ApiException('server broke', statusCode: 500)),
      contains('temporarily unavailable'),
    );
  });
}
