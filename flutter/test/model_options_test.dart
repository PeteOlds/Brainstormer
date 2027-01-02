import 'dart:convert';

import 'package:brainstormer/core/network/api_client.dart';
import 'package:brainstormer/core/network/auth_store.dart';
import 'package:brainstormer/core/utils/model_options.dart';
import 'package:brainstormer/features/prompts/prompts_repository.dart';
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

// BUG.199: real /api/model entries whose display names do NOT slugify to IDs.
const _catalogue = [
  {'id': 'opencode/hy4-flash-free', 'name': 'Hy4.1 flash Free'},
  {'id': 'opencode/deepseek-v4.1-flash-free', 'name': 'DeepSeek V4.1 Flash 1214 Free'},
  {'id': 'opencode/big-pickle', 'name': 'Big Pickle'},
];

String _naiveSlug(String name) =>
    'opencode/${name.toLowerCase().replaceAll(' ', '-')}';

void main() {
  test('BUG.199: OpenCode catalogue uses id as value and name as label', () {
    final options = parseModelOptions(_catalogue);
    expect(options.map((m) => m.id).toList(), [
      'opencode/hy4-flash-free',
      'opencode/deepseek-v4.1-flash-free',
      'opencode/big-pickle',
    ]);
    expect(options.first.label, 'Hy4.1 flash Free');

    // If a picker ever submits the label instead of the id, these assertions
    // (and the matching backend chain test) fail on the real catalogue shape.
    for (final entry in _catalogue) {
      final option = options.firstWhere((m) => m.label == entry['name']);
      expect(option.id, entry['id']);
    }
    for (final name in ['Hy4.1 flash Free', 'DeepSeek V4.1 Flash 1214 Free']) {
      final option = options.firstWhere((m) => m.label == name);
      expect(_naiveSlug(option.label), isNot(option.id));
    }
  });

  test('plain strings from Ollama and allowlists pass through', () {
    final options = parseModelOptions(['qwen2.5-coder:7b-instruct', '', null]);
    expect(options.map((m) => m.id).toList(), ['qwen2.5-coder:7b-instruct']);
    expect(options.first.label, 'qwen2.5-coder:7b-instruct');
  });

  test('map entries with only a model key still work', () {
    final options = parseModelOptions([
      {'model': 'llama3:8b'},
    ]);
    expect(options.single.id, 'llama3:8b');
    expect(options.single.label, 'llama3:8b');
  });

  test('providerModels returns catalogue IDs, never raw map text', () async {
    final repo = PromptsRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: _Store(),
        httpClient: MockClient((request) async {
          expect(request.url.path, '/api/v1/ollama/models');
          expect(request.url.queryParameters['provider'], 'opencode');
          return http.Response(
            jsonEncode({'success': true, 'data': {'models': _catalogue}}),
            200,
          );
        }),
      ),
    );
    expect(await repo.providerModels('opencode'), [
      'opencode/hy4-flash-free',
      'opencode/deepseek-v4.1-flash-free',
      'opencode/big-pickle',
    ]);
  });
}
