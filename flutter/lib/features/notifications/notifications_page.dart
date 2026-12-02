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
  int _tab = 0;
  int _subscriptionVersion = 0;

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
    final entityType = item['entity_type']?.toString();
    final payload = (item['payload'] as Map?) ?? const {};
    if (entityType == 'idea' && item['entity_id']?.toString().isNotEmpty == true) {
      Navigator.of(context).pushNamed(
        '/ideas/detail',
        arguments: item['entity_id'].toString(),
      );
    } else if (entityType == 'release' &&
        payload['parent_idea_id']?.toString().isNotEmpty == true) {
      Navigator.of(context).pushNamed(
        '/ideas/detail',
        arguments: payload['parent_idea_id'].toString(),
      );
    }
    await _refresh();
  }

  @override
  Widget build(BuildContext context) {
    final inbox = ref.watch(notificationInboxProvider('inbox'));
    return AppShell(
      title: 'Notifications',
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: SegmentedButton<int>(
              key: const Key('notification_tabs'),
              segments: const [
                ButtonSegment(value: 0, label: Text('Inbox'), icon: Icon(Icons.inbox)),
                ButtonSegment(
                  value: 1,
                  label: Text('Subscriptions'),
                  icon: Icon(Icons.tune),
                ),
              ],
              selected: {_tab},
              onSelectionChanged: (v) => setState(() => _tab = v.first),
            ),
          ),
          Expanded(
            child: _tab == 0 ? _inboxView(context, inbox) : _subscriptionsView(),
          ),
        ],
      ),
    );
  }

  Widget _inboxView(BuildContext context, AsyncValue<Map<String, dynamic>> inbox) {
    return inbox.when(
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
                            unread
                                ? Icons.notifications
                                : Icons.notifications_none,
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
    );
  }

  Widget _subscriptionsView() {
    return FutureBuilder<List<Map<String, dynamic>>>(
      key: ValueKey(_subscriptionVersion),
      future: ref.read(notificationsRepositoryProvider).subscriptions(),
      builder: (context, snap) {
        if (!snap.hasData) {
          return const Center(child: CircularProgressIndicator());
        }
        final rows = snap.data!;
        return ListView.builder(
          itemCount: rows.length,
          itemBuilder: (context, i) {
            final row = rows[i];
            return SwitchListTile(
              key: ValueKey('subscription_${row['event_type']}'),
              title: Text(row['event_type']?.toString() ?? ''),
              subtitle: const Text('Receive this event in your inbox'),
              value: row['enabled'] == true,
              onChanged: (value) async {
                await ref
                    .read(notificationsRepositoryProvider)
                    .setSubscription(row['event_type'].toString(), value);
                if (mounted) setState(() => _subscriptionVersion++);
              },
            );
          },
        );
      },
    );
  }
}
