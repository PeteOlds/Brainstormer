import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/theme/tokens.dart';
import '../../core/widgets/app_shell.dart';
import 'notifications_repository.dart';

class NotificationsPage extends ConsumerStatefulWidget {
  const NotificationsPage({super.key});

  @override
  ConsumerState<NotificationsPage> createState() => _NotificationsPageState();
}

class _NotificationsPageState extends ConsumerState<NotificationsPage> {
  Future<void> _refresh() async {
    ref.invalidate(notificationInboxProvider('inbox'));
    setState(() {});
  }

  Future<void> _open(Map<String, dynamic> item) async {
    final repo = ref.read(notificationsRepositoryProvider);
    if (item['read_at'] == null) {
      await repo.markRead(item['id'].toString());
    }
    if (!mounted) return;
    if (item['entity_type']?.toString() == 'idea' &&
        item['entity_id']?.toString().isNotEmpty == true) {
      Navigator.of(context).pushNamed(
        '/ideas/detail',
        arguments: item['entity_id'].toString(),
      );
    }
    await _refresh();
  }

  @override
  Widget build(BuildContext context) {
    final inbox = ref.watch(notificationInboxProvider('inbox'));
    return AppShell(
      title: 'Notifications',
      child: inbox.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(child: Text('Failed to load: $e')),
        data: (data) {
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) {
              ref.read(notificationUnreadProvider.notifier).state =
                  (data['unread_count'] as num?)?.toInt() ?? 0;
            }
          });
          final items = (data['notifications'] as List? ?? const [])
              .whereType<Map<String, dynamic>>()
              .toList();
          return Column(
            children: [
              Padding(
                padding: const EdgeInsets.all(AppSpacing.md),
                child: Row(
                  children: [
                    Text(
                      '${data['unread_count'] ?? 0} unread',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const Spacer(),
                    FilledButton.tonal(
                      onPressed: () async {
                        await ref
                            .read(notificationsRepositoryProvider)
                            .markAllRead();
                        await _refresh();
                      },
                      child: const Text('Mark all read'),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: items.isEmpty
                    ? const Center(child: Text('No notifications yet.'))
                    : ListView.builder(
                        itemCount: items.length,
                        itemBuilder: (context, i) {
                          final item = items[i];
                          final unread = item['read_at'] == null;
                          return ListTile(
                            key: ValueKey('notification_${item['id']}'),
                            leading: Icon(
                              unread ? Icons.notifications : Icons.notifications_none,
                              color: unread
                                  ? Theme.of(context).colorScheme.primary
                                  : null,
                            ),
                            title: Text(
                              '${item['event_type']} · ${item['payload']?['reference_code'] ?? ''}',
                            ),
                            subtitle: Text(item['created_at']?.toString() ?? ''),
                            onTap: () => _open(item),
                          );
                        },
                      ),
              ),
            ],
          );
        },
      ),
    );
  }
}
