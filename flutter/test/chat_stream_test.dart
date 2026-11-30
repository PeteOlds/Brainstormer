import 'dart:convert';

import 'package:brainstormer/core/network/api_client.dart';
import 'package:brainstormer/core/network/auth_store.dart';
import 'package:brainstormer/features/chat/chat_repository.dart';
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
  test('stream parses SSE delta and done events', () async {
    final sse = [
      'data: ${jsonEncode({'type': 'delta', 'text': 'Hello '})}\n\n',
      'data: ${jsonEncode({'type': 'delta', 'text': 'world'})}\n\n',
      'data: ${jsonEncode({'type': 'done', 'reply_id': 'r1', 'content': 'Hello world'})}\n\n',
    ].join();
    final client = ChatRepository(
      api: ApiClient(
        baseUrl: 'http://x',
        store: _Store(),
        httpClient: MockClient((_) async => http.Response(
              sse,
              200,
              headers: {'content-type': 'text/event-stream'},
            )),
      ),
    );
    final events = await client.stream('idea-1', 'hi').toList();
    expect(events.length, 3);
    expect(events.first['text'], 'Hello ');
    expect(events.last['type'], 'done');
  });
}
