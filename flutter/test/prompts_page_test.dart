import 'dart:convert';

import 'package:brainstormer/core/network/api_client.dart';
import 'package:brainstormer/core/providers.dart';
import 'package:brainstormer/features/prompts/prompts_page.dart';
import 'package:brainstormer/features/prompts/prompts_repository.dart';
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

Map<String, dynamic> _prompt(String id, String title,
        {bool isActive = true, int runs = 0, int failures = 0}) =>
    {
      'id': id,
      'title': title,
      'provider': 'ollama',
      'model_name': 'llama3:8b',
      'is_active': isActive,
      'interval_minutes': 60,
      'run_stats': {
        'run_count': runs,
        'failure_count': failures,
        'pending_run': false,
        'last_run_status': 'COMPLETED',
      },
    };

Widget _harness(ApiClient client, FakeAuthStore store, {bool admin = true}) =>
    ProviderScope(
      overrides: [
        apiClientProvider.overrideWithValue(client),
        authStoreProvider.overrideWithValue(store),
        currentUserProvider.overrideWith((ref) => <String, dynamic>{
              'id': admin ? 'u1' : 'u2',
              'role': admin ? 'ADMIN' : 'USER',
            }),
      ],
      child: const MaterialApp(home: PromptsPage()),
    );

void main() {
  test('REQ.148: repository sends q, is_active and page; parses health',
      () async {
    final calls = <Uri>[];
    final client = ApiClient(
      baseUrl: 'http://x',
      store: FakeAuthStore(),
      httpClient: MockClient((request) async {
        calls.add(request.url);
        if (request.url.path.endsWith('/admin/prompts/health')) {
          return _ok({
            'prompts': [
              {'id': 'p1', 'discard_pct': 87},
              {'id': 'p2', 'discard_pct': null},
            ],
          });
        }
        return _ok({
          'prompts': [
            _prompt('p1', 'Potential Applications', runs: 163, failures: 3),
            _prompt('p2', 'Retired Prompt', isActive: false),
          ],
          'total': 2,
          'page': 2,
          'pages': 2,
        });
      }),
    );
    final repo = PromptsRepository(api: client);
    final result = await repo.list(q: 'potential', isActive: true, page: 2);
    expect(result.total, 2);
    expect(result.pages, 2);
    expect(result.items.first.runCount, 163);
    expect(result.items.first.failureCount, 3);
    expect(calls.single.queryParameters, {
      'limit': '50',
      'page': '2',
      'q': 'potential',
      'is_active': 'true',
    });

    final health = await repo.discardPctByPrompt();
    expect(health, {'p1': 87});
  });

  testWidgets('REQ.148: shows lifetime counts and labelled 7-day discard',
      (tester) async {
    final healthCalls = <int>[];
    final queries = <Map<String, String>>[];
    final client = ApiClient(
      baseUrl: 'http://x',
      store: FakeAuthStore(),
      httpClient: MockClient((request) async {
        if (request.url.path.endsWith('/admin/prompts/health')) {
          healthCalls.add(1);
          return _ok({
            'prompts': [
              {'id': 'p1', 'discard_pct': 87},
              {'id': 'p2', 'discard_pct': 10},
            ],
          });
        }
        queries.add(request.url.queryParameters);
        return _ok({
          'prompts': [
            _prompt('p1', 'Potential Applications', runs: 163, failures: 3),
            _prompt('p2', 'Zero Runs'),
          ],
          'total': 2,
          'page': 1,
          'pages': 1,
        });
      }),
    );

    await tester.pumpWidget(_harness(client, FakeAuthStore()));
    await tester.pumpAndSettle();

    expect(
      find.text('Potential Applications — 163 runs / 3 failures'),
      findsOneWidget,
    );
    expect(find.textContaining('87% discarded (7d)'), findsOneWidget);
    expect(find.text('Zero Runs — 0 runs / 0 failures'), findsOneWidget);
    // Zero-run prompt shows no discard percentage.
    expect(
      find.byKey(const Key('prompt_subtitle_p2')),
      findsOneWidget,
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('prompt_subtitle_p2'))).data,
      isNot(contains('discarded')),
    );
    expect(healthCalls, hasLength(1));

    // Search and state filter go to the server.
    await tester.enterText(
      find.byKey(const Key('prompts_search')),
      'potential',
    );
    await tester.pumpAndSettle();
    expect(queries.last['q'], 'potential');

    await tester.tap(find.byKey(const Key('prompts_state_filter')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Paused').last);
    await tester.pumpAndSettle();
    expect(queries.last['is_active'], 'false');
    expect(queries.last['q'], 'potential');
  });

  testWidgets('REQ.148: non-admins see read-only list without health calls',
      (tester) async {
    final healthCalls = <int>[];
    final client = ApiClient(
      baseUrl: 'http://x',
      store: FakeAuthStore(),
      httpClient: MockClient((request) async {
        if (request.url.path.endsWith('/admin/prompts/health')) {
          healthCalls.add(1);
        }
        return _ok({
          'prompts': [_prompt('p1', 'Potential Applications', runs: 5)],
          'total': 1,
          'page': 1,
          'pages': 1,
        });
      }),
    );
    await tester.pumpWidget(_harness(client, FakeAuthStore(), admin: false));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('prompt_create')), findsNothing);
    expect(find.text('Potential Applications — 5 runs / 0 failures'),
        findsOneWidget);
    expect(find.byKey(const Key('prompts_search')), findsOneWidget);
    expect(healthCalls, isEmpty);
  });
}
