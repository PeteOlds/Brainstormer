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
  IdeasRepository repoWith(
    MockClientHandler handler,
  ) => IdeasRepository(
    api: ApiClient(baseUrl: 'http://x', store: _Store(), httpClient: MockClient(handler)),
  );

  test('guidedRefine start posts start flag and returns the question', () async {
    final calls = <http.Request>[];
    final repo = repoWith((request) async {
      calls.add(request);
      return http.Response(
        jsonEncode({
          'success': true,
          'data': {
            'session_id': 's1',
            'reply': {'role': 'assistant', 'content': 'Who feels this pain?'},
            'snapshot': null,
            'finalized': false,
          },
        }),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    final data = await repo.guidedRefine('idea-1', start: true);

    expect(calls.single.url.path, '/api/v1/ideas/idea-1/refine');
    expect(jsonDecode(calls.single.body), {'start': true});
    expect(data['finalized'], isFalse);
    expect((data['reply'] as Map)['content'], 'Who feels this pain?');
  });

  test('guidedRefine finalize posts finalize flag and returns snapshot', () async {
    final calls = <http.Request>[];
    final repo = repoWith((request) async {
      calls.add(request);
      return http.Response(
        jsonEncode({
          'success': true,
          'data': {
            'session_id': 's1',
            'reply': {'role': 'assistant', 'content': 'Refined idea snapshot saved.'},
            'snapshot': {
              'elevator_pitch': 'Inventory autopilot for small retailers',
              'target_audience': 'Independent retailers',
              'core_value_proposition': 'Stockouts prevented automatically',
              'monetization_strategy': 'Monthly subscription per store',
            },
            'finalized': true,
          },
        }),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    final data = await repo.guidedRefine('idea-1', finalize: true);

    expect(jsonDecode(calls.single.body), {'finalize': true});
    expect(data['finalized'], isTrue);
    final snapshot = data['snapshot'] as Map<String, dynamic>;
    expect(snapshot['elevator_pitch'], 'Inventory autopilot for small retailers');
  });

  test('applyStructuredFields PATCHes structured_content (REQ.132)', () async {
    final calls = <http.Request>[];
    final repo = repoWith((request) async {
      calls.add(request);
      return http.Response(
        jsonEncode({
          'success': true,
          'data': {'idea': {'id': 'idea-1'}},
        }),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    await repo.applyStructuredFields('idea-1', {
      'elevator_pitch': 'New pitch',
      'target_audience': 'Night-shift nurses',
    });

    expect(calls.single.method, 'PATCH');
    expect(calls.single.url.path, '/api/v1/ideas/idea-1');
    expect(jsonDecode(calls.single.body), {
      'structured_content': {
        'elevator_pitch': 'New pitch',
        'target_audience': 'Night-shift nurses',
      },
    });
  });

  test('refineSnapshotDiff returns changed non-empty fields only', () {
    final diff = refineSnapshotDiff(
      {'elevator_pitch': 'Old pitch', 'target_audience': 'Same people'},
      {
        'elevator_pitch': 'New pitch',
        'target_audience': 'Same people',
        'core_value_proposition': '',
        'monetization_strategy': 'Subscription',
      },
    );
    expect(diff, {'elevator_pitch': 'New pitch', 'monetization_strategy': 'Subscription'});
  });
}
