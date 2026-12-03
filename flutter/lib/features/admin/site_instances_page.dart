import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/theme/tokens.dart';
import '../../core/widgets/app_shell.dart';
import 'admin_repository.dart';

const _entitlementKeys = [
  'core',
  'hosted_ai',
  'chat',
  'extra_guides',
  'custom_deploy',
];

final siteInstancesProvider =
    FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return ref.watch(adminRepositoryProvider).instances();
});

class SiteInstancesPage extends ConsumerStatefulWidget {
  const SiteInstancesPage({super.key});

  @override
  ConsumerState<SiteInstancesPage> createState() => _SiteInstancesPageState();
}

class _SiteInstancesPageState extends ConsumerState<SiteInstancesPage> {
  Future<void> _reload() async {
    ref.invalidate(siteInstancesProvider);
    setState(() {});
  }

  Future<void> _create() async {
    final numberCtrl = TextEditingController();
    final nameCtrl = TextEditingController();
    final messenger = ScaffoldMessenger.of(context);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('New instance'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: numberCtrl,
              decoration: const InputDecoration(labelText: 'Instance number'),
              keyboardType: TextInputType.number,
            ),
            TextField(
              controller: nameCtrl,
              decoration: const InputDecoration(labelText: 'Name'),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Create'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    final number = int.tryParse(numberCtrl.text.trim());
    if (number == null || nameCtrl.text.trim().isEmpty) {
      messenger.showSnackBar(
        const SnackBar(content: Text('Enter a number and a name.')),
      );
      return;
    }
    try {
      await ref
          .read(adminRepositoryProvider)
          .createInstance(number, nameCtrl.text.trim());
      await _reload();
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text('Create failed: $e')));
    }
  }

  Future<void> _edit(Map<String, dynamic> instance) async {
    final id = instance['id'].toString();
    final ctrl = <String, TextEditingController>{
      'renewal_date': TextEditingController(
        text: instance['renewal_date']?.toString() ?? '',
      ),
      'comment': TextEditingController(text: instance['comment']?.toString() ?? ''),
      'payment_reference': TextEditingController(
        text: instance['payment_reference']?.toString() ?? '',
      ),
      'amount_paid': TextEditingController(
        text: instance['amount_paid']?.toString() ?? '',
      ),
      'currency': TextEditingController(
        text: instance['currency']?.toString() ?? 'NZD',
      ),
      'paid_by': TextEditingController(text: instance['paid_by']?.toString() ?? ''),
    };
    var isPaid = instance['is_free'] != true;
    var renewalDate = ctrl['renewal_date']!.text.trim();
    var promotional = instance['promotional'] == true;
    var charitable = instance['charitable'] == true;
    final messenger = ScaffoldMessenger.of(context);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text('Instance ${instance['number']}'),
          content: SizedBox(
            width: 480,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  SwitchListTile(
                    title: const Text('Paid instance'),
                    subtitle: const Text('Off means this is the free default site'),
                    value: isPaid,
                    onChanged: (v) => setDialogState(() => isPaid = v),
                  ),
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(
                      'Renewal date: ${renewalDate.isEmpty ? 'none' : renewalDate}',
                    ),
                    trailing: Wrap(
                      children: [
                        IconButton(
                          icon: const Icon(Icons.calendar_month, size: 18),
                          tooltip: 'Choose future date',
                          onPressed: () async {
                            final now = DateTime.now();
                            final picked = await showDatePicker(
                              context: ctx,
                              initialDate: DateTime.tryParse(renewalDate) ??
                                  now.add(const Duration(days: 1)),
                              firstDate: now.add(const Duration(days: 1)),
                              lastDate: now.add(const Duration(days: 3650)),
                            );
                            if (picked != null) {
                              setDialogState(() =>
                                  renewalDate = picked.toIso8601String().substring(0, 10));
                            }
                          },
                        ),
                        IconButton(
                          icon: const Icon(Icons.clear, size: 18),
                          tooltip: 'Clear',
                          onPressed: () =>
                              setDialogState(() => renewalDate = ''),
                        ),
                      ],
                    ),
                  ),
                  for (final key in [
                    'comment',
                    'payment_reference',
                    'currency',
                    'paid_by',
                  ])
                    TextField(
                      controller: ctrl[key],
                      decoration: InputDecoration(
                        labelText: key.replaceAll('_', ' '),
                      ),
                    ),
                  TextField(
                    controller: ctrl['amount_paid'],
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: InputDecoration(
                      labelText: 'Amount paid',
                      prefixText: '${ctrl['currency']!.text.trim()} ',
                    ),
                  ),
                  SwitchListTile(
                    title: const Text('Promotional'),
                    value: promotional,
                    onChanged: (v) => setDialogState(() => promotional = v),
                  ),
                  SwitchListTile(
                    title: const Text('Charitable'),
                    value: charitable,
                    onChanged: (v) => setDialogState(() => charitable = v),
                  ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
    if (ok != true) return;
    final body = <String, dynamic>{
      'is_free': !isPaid,
      'promotional': promotional,
      'charitable': charitable,
      'currency': ctrl['currency']!.text.trim(),
      'comment': ctrl['comment']!.text,
      'paid_by': ctrl['paid_by']!.text,
    };
    body['renewal_date'] = renewalDate.isEmpty ? null : renewalDate;
    final reference = ctrl['payment_reference']!.text.trim();
    body['payment_reference'] = reference.isEmpty ? null : reference;
    body['amount_paid'] = double.tryParse(ctrl['amount_paid']!.text.trim());
    try {
      await ref.read(adminRepositoryProvider).updateInstance(id, body);
      await _reload();
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text('Save failed: $e')));
    }
  }

  Future<void> _entitlements(Map<String, dynamic> instance) async {
    final dialogContext = context;
    final messenger = ScaffoldMessenger.of(context);
    final id = instance['id'].toString();
    final repo = ref.read(adminRepositoryProvider);
    final data = await repo.instanceEntitlements(id);
    final granted = (data['granted'] as List? ?? const []).map((e) => e.toString()).toSet();
    final overrides = (data['overrides'] as List? ?? const [])
        .whereType<Map<String, dynamic>>()
        .toList();
    final limitsByKey = {
      for (final row in overrides)
        row['key']?.toString() ?? '':
            Map<String, dynamic>.from((row['limits'] as Map?) ?? const {}),
    };
    final versionNotifier = ValueNotifier<int>(0);
    await showDialog<void>(
      // ignore: use_build_context_synchronously
      context: dialogContext,
      builder: (ctx) => AlertDialog(
        title: Text('Entitlements — ${instance['number']}'),
        content: SizedBox(
          width: 420,
          child: ValueListenableBuilder<int>(
            valueListenable: versionNotifier,
            builder: (context, version, child) => Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                for (final key in _entitlementKeys)
                  SwitchListTile(
                    title: Text(key),
                    value: granted.contains(key),
                    onChanged: (value) async {
                      try {
                        await repo.setEntitlement(
                          id,
                          key,
                          value,
                          limitsByKey[key] ?? {},
                        );
                        if (value) {
                          granted.add(key);
                        } else {
                          granted.remove(key);
                        }
                        versionNotifier.value++;
                      } catch (e) {
                        messenger.showSnackBar(
                          SnackBar(content: Text('Update failed: $e')),
                        );
                      }
                    },
                  ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final rows = ref.watch(siteInstancesProvider);
    return AppShell(
      title: 'Instances',
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Row(
              children: [
                Text(
                  'Instances',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const Spacer(),
                FilledButton.icon(
                  key: const Key('create_instance'),
                  icon: const Icon(Icons.add),
                  label: const Text('New instance'),
                  onPressed: _create,
                ),
              ],
            ),
          ),
          Expanded(
            child: rows.when(
              loading: () => const Center(child: CircularProgressIndicator()),
              error: (e, _) => Center(child: Text('Failed to load: $e')),
              data: (items) => ListView.builder(
                itemCount: items.length,
                itemBuilder: (context, i) {
                  final inst = items[i];
                  return ListTile(
                    key: ValueKey('instance_${inst['id']}'),
                    leading: CircleAvatar(child: Text('${inst['number']}')),
                    title: Text(inst['name']?.toString() ?? ''),
                    subtitle: Text(
                      '${inst['is_free'] == true ? 'Free' : 'Paid'} · ${inst['status'] ?? ''}',
                    ),
                    trailing: Wrap(
                      children: [
                        IconButton(
                          icon: const Icon(Icons.edit_outlined),
                          tooltip: 'Edit billing',
                          onPressed: () => _edit(inst),
                        ),
                        IconButton(
                          icon: const Icon(Icons.key_outlined),
                          tooltip: 'Entitlements',
                          onPressed: () => _entitlements(inst),
                        ),
                      ],
                    ),
                  );
                },
              ),
            ),
          ),
        ],
      ),
    );
  }
}
