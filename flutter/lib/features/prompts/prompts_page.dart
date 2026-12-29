import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/auth_helpers.dart';
import '../../core/providers.dart';
import '../../core/theme/tokens.dart';
import '../../core/widgets/app_shell.dart';
import 'prompt_models.dart';
import 'prompts_repository.dart';

/// Prompt list: title with run/failure counts, provider/model/state and
/// 7-day discard percentage (REQ.148). Search and state filters are server-side.
class PromptsPage extends ConsumerStatefulWidget {
  const PromptsPage({super.key});

  @override
  ConsumerState<PromptsPage> createState() => _PromptsPageState();
}

class _PromptsPageState extends ConsumerState<PromptsPage> {
  final _search = TextEditingController();
  Timer? _debounce;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  void _refresh() {
    ref.invalidate(promptsListProvider);
    ref.invalidate(promptsHealthProvider);
  }

  void _setQuery(String value) {
    ref.read(promptsFilterProvider.notifier).update(
          (s) => s.copyWith(q: value, page: 1),
        );
  }

  void _setQueryDebounced(String value) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 250), () {
      if (mounted) _setQuery(value);
    });
  }

  void _setPage(int page) {
    ref.read(promptsFilterProvider.notifier).update(
          (s) => s.copyWith(page: page),
        );
  }

  @override
  Widget build(BuildContext context) {
    final prompts = ref.watch(promptsListProvider);
    final health = ref.watch(promptsHealthProvider).value ?? const <String, num>{};
    final filter = ref.watch(promptsFilterProvider);
    final user = ref.watch(currentUserProvider);
    final isAdmin = currentUserIsAdmin(user);
    return AppShell(
      title: 'Prompts',
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.md,
              AppSpacing.md,
              AppSpacing.md,
              0,
            ),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    key: const Key('prompts_search'),
                    controller: _search,
                    decoration: InputDecoration(
                      labelText: 'Search prompts (title, provider, model)',
                      prefixIcon: const Icon(Icons.search),
                      suffixIcon: _search.text.isNotEmpty
                          ? IconButton(
                              key: const Key('prompts_search_clear'),
                              icon: const Icon(Icons.clear),
                              onPressed: () {
                                _search.clear();
                                _debounce?.cancel();
                                _setQuery('');
                              },
                            )
                          : null,
                    ),
                    onChanged: _setQueryDebounced,
                    onSubmitted: (v) {
                      _debounce?.cancel();
                      _setQuery(v);
                    },
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                SizedBox(
                  width: 130,
                  child: DropdownButtonFormField<String>(
                    key: const Key('prompts_state_filter'),
                    initialValue: filter.isActive == null
                        ? 'all'
                        : (filter.isActive! ? 'active' : 'paused'),
                    decoration: const InputDecoration(labelText: 'State'),
                    items: const [
                      DropdownMenuItem(value: 'all', child: Text('All')),
                      DropdownMenuItem(value: 'active', child: Text('Active')),
                      DropdownMenuItem(value: 'paused', child: Text('Paused')),
                    ],
                    onChanged: (v) => ref
                        .read(promptsFilterProvider.notifier)
                        .update(
                          (s) => s.copyWith(
                            isActive: v == 'active'
                                ? true
                                : (v == 'paused' ? false : null),
                            clearActive: v == 'all' || v == null,
                            page: 1,
                          ),
                        ),
                  ),
                ),
              ],
            ),
          ),
          if (isAdmin)
            Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  key: const Key('prompt_create'),
                  icon: const Icon(Icons.add),
                  label: const Text('Create Prompt'),
                  onPressed: () => Navigator.of(context)
                      .pushNamed('/prompts/form')
                      .then((_) => _refresh()),
                ),
              ),
            ),
          Expanded(
            child: prompts.when(
              loading: () =>
                  const Center(child: CircularProgressIndicator()),
              error: (e, _) => Center(child: Text('Failed to load: $e')),
              data: (result) => Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.md,
                    ),
                    child: Row(
                      children: [
                        Text(
                          '${result.total} matching prompts',
                          key: const Key('prompts_total'),
                        ),
                        const Spacer(),
                        TextButton(
                          key: const Key('prompts_page_prev'),
                          onPressed: result.page > 1
                              ? () => _setPage(result.page - 1)
                              : null,
                          child: const Text('Previous'),
                        ),
                        Text(
                          'Page ${result.page} of '
                          '${result.pages < 1 ? 1 : result.pages}',
                        ),
                        TextButton(
                          key: const Key('prompts_page_next'),
                          onPressed: result.page < result.pages
                              ? () => _setPage(result.page + 1)
                              : null,
                          child: const Text('Next'),
                        ),
                      ],
                    ),
                  ),
                  Expanded(
                    child: result.items.isEmpty
                        ? const Center(
                            child: Text('No prompts match these filters.'),
                          )
                        : ListView.builder(
                            itemCount: result.items.length,
                            itemBuilder: (context, i) => _PromptTile(
                              prompt: result.items[i],
                              isAdmin: isAdmin,
                              discardPct: health[result.items[i].id],
                              onChanged: _refresh,
                            ),
                          ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _PromptTile extends ConsumerWidget {
  const _PromptTile({
    required this.prompt,
    required this.isAdmin,
    required this.discardPct,
    required this.onChanged,
  });

  final PromptSummary prompt;
  final bool isAdmin;
  final num? discardPct;
  final VoidCallback onChanged;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final showDiscard = discardPct != null && prompt.runCount > 0;
    return Card(
      margin: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md, vertical: AppSpacing.xs),
      child: ListTile(
        title: Text(
          '${prompt.title} — ${prompt.runCount} runs / '
          '${prompt.failureCount} failures',
          key: Key('prompt_title_${prompt.id}'),
        ),
        subtitle: Text(
          [
            '${prompt.provider} · ${prompt.modelName} · '
            '${prompt.isActive ? 'active' : 'paused'}',
            // REQ.148: lifetime runs vs 7-day discard are labelled explicitly.
            if (showDiscard) '${discardPct!.round()}% discarded (7d)',
          ].join(' · '),
          key: Key('prompt_subtitle_${prompt.id}'),
        ),
        onTap: isAdmin
            ? () => Navigator.of(context)
                .pushNamed('/prompts/form', arguments: prompt.id)
                .then((_) => onChanged())
            : null,
        trailing: isAdmin
            ? PopupMenuButton<String>(
                onSelected: (v) => _act(context, ref, v),
                itemBuilder: (context) => const [
                  PopupMenuItem(value: 'dashboard', child: Text('Dashboard')),
                  PopupMenuItem(value: 'run', child: Text('Run Now')),
                  PopupMenuItem(value: 'edit', child: Text('Edit')),
                  PopupMenuItem(value: 'delete', child: Text('Delete')),
                ],
              )
            : null,
      ),
    );
  }

  Future<void> _act(
      BuildContext context, WidgetRef ref, String action) async {
    final repo = ref.read(promptsRepositoryProvider);
    try {
      switch (action) {
        case 'dashboard':
          if (context.mounted) {
            Navigator.of(context).pushNamed(
              '/admin/prompts/detail',
              arguments: prompt.id,
            );
          }
        case 'run':
          await repo.runNow(prompt.id);
          if (context.mounted) {
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(content: Text('Run enqueued')),
            );
          }
        case 'edit':
          if (context.mounted) {
            Navigator.of(context).pushNamed('/prompts/form',
                arguments: prompt.id);
          }
        case 'delete':
          final confirm = await showDialog<bool>(
            context: context,
            builder: (context) => AlertDialog(
              title: const Text('Delete prompt?'),
              actions: [
                TextButton(
                    onPressed: () =>
                        Navigator.of(context).pop(false),
                    child: const Text('Cancel')),
                FilledButton(
                    onPressed: () =>
                        Navigator.of(context).pop(true),
                    child: const Text('Delete')),
              ],
            ),
          );
          if (confirm == true) {
            await repo.remove(prompt.id);
            onChanged();
          }
      }
    } catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed: $e')),
        );
      }
    }
  }
}
