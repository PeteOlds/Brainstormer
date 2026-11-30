import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/network/api_client.dart';
import '../../core/providers.dart';
import 'chat_models.dart';

class ChatRepository {
  ChatRepository({required this.api});

  final ApiClient api;

  Future<List<ChatSessionModel>> sessions(String ideaId) async {
    final data = await api.get('/api/v1/ideas/$ideaId/chat');
    final list =
        ((data as Map<String, dynamic>)['sessions'] as List? ?? []);
    return [
      for (final e in list)
        ChatSessionModel.fromJson(
            (e as Map).map((k, v) => MapEntry(k.toString(), v)))
    ];
  }

  /// SSE stream of {type: delta|reset|done|error} events.
  Stream<Map<String, dynamic>> stream(String ideaId, String message) async* {
    final response = await api.streamPost(
      '/api/v1/ideas/$ideaId/chat/stream',
      body: {'message': message},
    );
    if (response.statusCode != 200) {
      throw ApiException(
        'Chat stream failed (${response.statusCode}).',
        statusCode: response.statusCode,
      );
    }
    await for (final line
        in response.stream.transform(utf8.decoder).transform(const LineSplitter())) {
      if (!line.startsWith('data: ')) continue;
      yield Map<String, dynamic>.from(
        jsonDecode(line.substring(6)) as Map<String, dynamic>,
      );
    }
  }

  Future<ChatTurnModel> send(String ideaId, String message) async {
    final data = await api.post('/api/v1/ideas/$ideaId/chat',
        body: {'message': message});
    final map = data as Map<String, dynamic>;
    final reply = map['reply'];
    return ChatTurnModel.fromJson(
        (reply as Map).map((k, v) => MapEntry(k.toString(), v)));
  }
}

final chatRepositoryProvider = Provider<ChatRepository>(
    (ref) => ChatRepository(api: ref.watch(apiClientProvider)));

final chatSessionsProvider = FutureProvider.family
    .autoDispose<List<ChatSessionModel>, String>((ref, ideaId) async {
  return ref.watch(chatRepositoryProvider).sessions(ideaId);
});
