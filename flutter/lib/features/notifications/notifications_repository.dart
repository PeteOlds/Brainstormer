import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/network/api_client.dart';
import '../../core/providers.dart';

class NotificationsRepository {
  NotificationsRepository({required this.api});

  final ApiClient api;

  Future<Map<String, dynamic>> inbox() async {
    final data = await api.get('/api/v1/notifications');
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<void> markRead(String id) async {
    await api.post('/api/v1/notifications/$id/read');
  }

  Future<void> markAllRead() async {
    await api.post('/api/v1/notifications/read-all');
  }

  Future<List<Map<String, dynamic>>> subscriptions() async {
    final data = await api.get('/api/v1/notifications/subscriptions');
    final list = (data as Map<String, dynamic>)['subscriptions'] as List? ?? [];
    return [for (final e in list) Map<String, dynamic>.from(e as Map)];
  }

  Future<void> setSubscription(String eventType, bool enabled) async {
    await api.put(
      '/api/v1/notifications/subscriptions/$eventType',
      body: {'enabled': enabled},
    );
  }
}

/// Badge count, updated by the notification centre. Kept local so the
/// shared header never triggers a network request just to render.
final notificationUnreadProvider = StateProvider<int>((ref) => 0);

final notificationsRepositoryProvider = Provider<NotificationsRepository>(
  (ref) => NotificationsRepository(api: ref.watch(apiClientProvider)),
);

final notificationInboxProvider = FutureProvider.autoDispose
    .family<Map<String, dynamic>, String>((ref, key) async {
  return ref.watch(notificationsRepositoryProvider).inbox();
});
