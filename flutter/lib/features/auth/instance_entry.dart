import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/providers.dart';
import 'auth_controller.dart';
import 'auth_models.dart';

/// Single place that persists a tenant switch and updates the shared
/// providers. Used by the login picker and by the ?instance= deep link so
/// both paths keep tokens, user flags and the site chip in sync.
Future<void> enterInstance(WidgetRef ref, InstanceSummary instance) async {
  final label = 'Site ${instance.number} · ${instance.name}';
  final user = await ref.read(authRepositoryProvider).switchInstance(instance.id);
  final store = ref.read(authStoreProvider);
  await store.saveSession(
    accessToken: (await store.readAccessToken()) ?? '',
    refreshToken: (await store.readRefreshToken()) ?? '',
    user: user,
    instanceId: instance.id,
    instanceLabel: label,
  );
  ref.read(currentUserProvider.notifier).state = user;
  ref.read(currentInstanceProvider.notifier).state = instance.id;
  ref.read(currentInstanceLabelProvider.notifier).state = label;
}
