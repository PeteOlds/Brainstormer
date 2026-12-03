import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/theme/tokens.dart';
import '../../core/widgets/app_shell.dart';
import 'admin_repository.dart';

final peopleProvider = FutureProvider.autoDispose<Map<String, dynamic>>(
  (ref) => ref.read(adminRepositoryProvider).people(),
);

class PeoplePage extends ConsumerStatefulWidget {
  const PeoplePage({super.key});

  @override
  ConsumerState<PeoplePage> createState() => _PeoplePageState();
}

class _PeoplePageState extends ConsumerState<PeoplePage> {
  int _tab = 0;
  String? _temporaryPassword;

  Future<void> _reset(String instanceId, String userId, String email) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Reset password?'),
        content: Text('A temporary password will be generated for $email.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Reset'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      final data = await ref.read(adminRepositoryProvider).resetMemberPassword(
            instanceId,
            userId,
          );
      if (!mounted) return;
      setState(() => _temporaryPassword = data['temp_password']?.toString());
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Reset failed: $e')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = ref.watch(peopleProvider);
    return AppShell(
      title: 'People',
      child: data.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(child: Text('Failed to load: $e')),
        data: (payload) {
          final people = (payload['people'] as List? ?? const [])
              .whereType<Map<String, dynamic>>()
              .toList();
          final sites = (payload['sites'] as List? ?? const [])
              .whereType<Map<String, dynamic>>()
              .toList();
          return Column(
            children: [
              if (_temporaryPassword != null)
                Card(
                  child: ListTile(
                    title: const Text('Temporary password'),
                    subtitle: SelectableText(_temporaryPassword!),
                    trailing: IconButton(
                      icon: const Icon(Icons.copy),
                      onPressed: () async {
                        await Clipboard.setData(
                          ClipboardData(text: _temporaryPassword!),
                        );
                      },
                    ),
                  ),
                ),
              Padding(
                padding: const EdgeInsets.all(AppSpacing.md),
                child: SegmentedButton<int>(
                  segments: const [
                    ButtonSegment(value: 0, label: Text('Users'), icon: Icon(Icons.people)),
                    ButtonSegment(value: 1, label: Text('Sites'), icon: Icon(Icons.storage)),
                  ],
                  selected: {_tab},
                  onSelectionChanged: (v) => setState(() => _tab = v.first),
                ),
              ),
              Expanded(
                child: _tab == 0
                    ? ListView.builder(
                        itemCount: people.length,
                        itemBuilder: (context, i) {
                          final p = people[i];
                          final memberships =
                              (p['memberships'] as List? ?? const []).cast<Map<String, dynamic>>();
                          return ListTile(
                            key: ValueKey('person_${p['id']}'),
                            title: Text('${p['email']}'),
                            subtitle: Text(
                              memberships
                                  .map((m) => 'Site ${m['instance_number']} (${m['role']})')
                                  .join(', '),
                            ),
                            trailing: memberships.isEmpty
                                ? null
                                : IconButton(
                                    icon: const Icon(Icons.lock_reset, size: 18),
                                    tooltip: 'Reset password',
                                    onPressed: () => _reset(
                                      memberships.first['instance_id'].toString(),
                                      p['id'].toString(),
                                      p['email'].toString(),
                                    ),
                                  ),
                          );
                        },
                      )
                    : ListView.builder(
                        itemCount: sites.length,
                        itemBuilder: (context, i) {
                          final s = sites[i];
                          final members =
                              (s['members'] as List? ?? const []).cast<Map<String, dynamic>>();
                          return ExpansionTile(
                            key: ValueKey('site_${s['id']}'),
                            title: Text('Site ${s['number']} · ${s['name']}'),
                            subtitle: Text('${members.length} members'),
                            children: [
                              for (final m in members)
                                ListTile(
                                  title: Text('${m['email']}'),
                                  subtitle: Text('${m['role']}'),
                                  trailing: IconButton(
                                    icon: const Icon(Icons.lock_reset, size: 18),
                                    tooltip: 'Reset password',
                                    onPressed: () => _reset(
                                      s['id'].toString(),
                                      m['user_id'].toString(),
                                      m['email'].toString(),
                                    ),
                                  ),
                                ),
                            ],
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
