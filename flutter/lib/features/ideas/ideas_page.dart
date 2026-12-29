import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/providers.dart';
import '../../core/theme/tokens.dart';
import '../../core/widgets/app_shell.dart';
import 'idea_models.dart';
import 'ideas_controller.dart';
import 'widgets/vote_control.dart';
import 'package:brainstormer/core/auth_helpers.dart';

/// Prev/Next pagination bar for the Ideas list (BUG.111). The backend
/// paginates and the controller tracks page/pages, but no UI ever
/// rendered controls, so pages beyond the first were unreachable.
class IdeasPaginationBar extends StatelessWidget {
  const IdeasPaginationBar({
    super.key,
    required this.page,
    required this.pages,
    required this.total,
    required this.onPrevious,
    required this.onNext,
  });

  final int page;
  final int pages;
  final int total;
  final VoidCallback? onPrevious;
  final VoidCallback? onNext;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm,
      ),
      child: Row(
        children: [
          TextButton.icon(
            key: const Key('ideas_prev_page'),
            onPressed: page > 1 ? onPrevious : null,
            icon: const Icon(Icons.arrow_back, size: 16),
            label: const Text('Previous'),
          ),
          Expanded(
            child: Text(
              'Page $page of $pages · $total matching ideas',
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
          TextButton.icon(
            key: const Key('ideas_next_page'),
            onPressed: page < pages ? onNext : null,
            icon: const Icon(Icons.arrow_forward, size: 16),
            label: const Text('Next'),
          ),
        ],
      ),
    );
  }
}

/// Ideas dashboard: server-side filters, list, votes, admin status menu.
class IdeasPage extends ConsumerStatefulWidget {
  const IdeasPage({
    super.key,
    this.initialStatus,
    this.initialPrompt,
    this.initialModel,
  });

  final String? initialStatus;
  final String? initialPrompt;
  final String? initialModel;

  @override
  ConsumerState<IdeasPage> createState() => _IdeasPageState();
}

class _IdeasPageState extends ConsumerState<IdeasPage> {
  final _search = TextEditingController();
  final _scrollController = ScrollController();

  void _goToPage(int page) {
    setState(_selected.clear);
    if (_scrollController.hasClients) _scrollController.jumpTo(0);
    ref.read(ideasControllerProvider.notifier).load(page: page);
  }

  @override
  void dispose() {
    _scrollController.dispose();
    _search.dispose();
    super.dispose();
  }
  bool _selecting = false;
  bool _semantic = false;
  String _semanticQuery = '';
  final Set<String> _selected = {};

  @override
  void initState() {
    super.initState();
    final hasFilter =
        widget.initialStatus != null ||
        widget.initialPrompt != null ||
        widget.initialModel != null;
    if (hasFilter) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        ref
            .read(ideasControllerProvider.notifier)
            .setFilter(
              IdeasFilter(
                status: widget.initialStatus ?? 'ACTIVE_ONLY',
                promptConfigId: widget.initialPrompt,
                model: widget.initialModel,
              ),
            );
      });
    } else {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        ref.read(ideasControllerProvider.notifier).load();
      });
    }
  }

  Widget _semanticResults(BuildContext context, String query) {
    return FutureBuilder<List<Map<String, dynamic>>>(
      future: ref.read(ideasRepositoryProvider).semanticSearch(query),
      builder: (ctx, snap) {
        if (snap.connectionState == ConnectionState.waiting) {
          return const Padding(
            padding: EdgeInsets.all(AppSpacing.md),
            child: LinearProgressIndicator(),
          );
        }
        if (snap.hasError) {
          return Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Text('Semantic search failed: ${snap.error}'),
          );
        }
        final hits = snap.data ?? const [];
        if (hits.isEmpty) {
          return const Padding(
            padding: EdgeInsets.all(AppSpacing.md),
            child: Text('No semantic matches.'),
          );
        }
        return Container(
          margin: const EdgeInsets.fromLTRB(
            AppSpacing.md,
            0,
            AppSpacing.md,
            AppSpacing.sm,
          ),
          decoration: BoxDecoration(
            border: Border.all(color: Theme.of(ctx).colorScheme.outlineVariant),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.all(AppSpacing.sm),
                child: Text(
                  'Semantic matches',
                  style: Theme.of(ctx).textTheme.titleSmall,
                ),
              ),
              for (final hit in hits)
                ListTile(
                  dense: true,
                  key: ValueKey('semantic_${hit['idea_id']}_${hit['kind']}'),
                  title: Text(
                    '${hit['reference_code'] ?? ''} ${hit['title'] ?? ''}',
                  ),
                  subtitle: Text(
                    '${hit['kind']} · ${hit['score']} · ${hit['snippet'] ?? ''}',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  onTap: () => Navigator.of(ctx).pushNamed(
                    '/ideas/detail',
                    arguments: hit['idea_id']?.toString() ?? '',
                  ),
                ),
            ],
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(ideasControllerProvider);
    final user = ref.watch(currentUserProvider);
    final isAdmin = currentUserIsAdmin(user);
    return AppShell(
      title: 'Ideas',
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    _selecting
                        ? '${_selected.length} selected'
                        : '${state.total} matching ideas',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                if (isAdmin)
                  TextButton.icon(
                    key: const Key('ideas_select_toggle'),
                    icon: Icon(
                      _selecting ? Icons.close : Icons.checklist_outlined,
                    ),
                    label: Text(_selecting ? 'Cancel' : 'Select'),
                    onPressed: () => setState(() {
                      _selecting = !_selecting;
                      _selected.clear();
                    }),
                  ),
                if (_selecting)
                  IconButton(
                    key: const Key('ideas_select_all'),
                    icon: const Icon(Icons.select_all),
                    tooltip: 'Select all on this page',
                    onPressed: () => setState(() {
                      final ids = state.items.map((e) => e.id).toSet();
                      if (_selected.length == ids.length) {
                        _selected.clear();
                      } else {
                        _selected
                          ..clear()
                          ..addAll(ids);
                      }
                    }),
                  ),
                IconButton(
                  key: const Key('ideas_refresh'),
                  icon: const Icon(Icons.refresh),
                  tooltip: 'Refresh',
                  onPressed: () =>
                      ref.read(ideasControllerProvider.notifier).load(),
                ),
                IconButton(
                  key: const Key('ideas_create'),
                  icon: const Icon(Icons.add),
                  tooltip: 'Create new idea',
                  onPressed: () =>
                      Navigator.of(context).pushNamed('/ideas/create'),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
            child: Row(
              children: [
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: state.filter.status,
                    decoration: const InputDecoration(labelText: 'Status'),
                    items: [
                      const DropdownMenuItem(
                        value: 'ACTIVE_ONLY',
                        child: Text('Active Only (default)'),
                      ),
                      const DropdownMenuItem(
                        value: '',
                        child: Text('All Statuses'),
                      ),
                      for (final s in ideaStatuses)
                        DropdownMenuItem(value: s, child: Text(s)),
                    ],
                    onChanged: (v) => ref
                        .read(ideasControllerProvider.notifier)
                        .setFilter(
                          state.filter.copyWith(status: v ?? 'ACTIVE_ONLY'),
                        ),
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: TextField(
                    controller: _search,
                    decoration: InputDecoration(
                      labelText: 'Search',
                      prefixIcon: Icon(Icons.search),
                      suffixIcon: _search.text.isNotEmpty
                          ? IconButton(
                              icon: const Icon(Icons.clear),
                              onPressed: () {
                                _search.clear();
                                ref
                                    .read(ideasControllerProvider.notifier)
                                    .setFilter(state.filter.copyWith(
                                        search: ''));
                              },
                            )
                          : null,
                    ),
                    onSubmitted: (v) {
                      if (_semantic) {
                        setState(() => _semanticQuery = v);
                      } else {
                        ref
                            .read(ideasControllerProvider.notifier)
                            .setFilter(state.filter.copyWith(search: v));
                      }
                    },
                  ),
                ),
                Tooltip(
                  message: _semantic ? 'Semantic search on' : 'Use semantic search',
                  child: InkWell(
                    key: const Key('ideas_semantic_toggle'),
                    onTap: () => setState(() => _semantic = !_semantic),
                    child: Padding(
                      padding: const EdgeInsets.all(2),
                      child: Icon(
                        _semantic ? Icons.auto_awesome : Icons.search,
                        size: 16,
                        color: _semantic
                            ? Theme.of(context).colorScheme.primary
                            : null,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (_semantic && _semanticQuery.isNotEmpty)
            _semanticResults(context, _semanticQuery),
          if (state.filter.promptConfigId != null || state.filter.model != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.md,
                AppSpacing.sm,
                AppSpacing.md,
                0,
              ),
              child: Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.xs,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text(
                    'Filtered by',
                    style: Theme.of(context).textTheme.labelMedium,
                  ),
                  if (state.filter.promptConfigId != null)
                    Chip(
                      key: const Key('ideas_prompt_chip'),
                      label: Text(
                        'Prompt ${state.filter.promptConfigId!.split('-').first}',
                      ),
                    ),
                  if (state.filter.model != null)
                    Chip(
                      key: const Key('ideas_model_chip'),
                      label: Text('Model ${state.filter.model}'),
                    ),
                  ActionChip(
                    key: const Key('ideas_clear_deep_filter'),
                    avatar: const Icon(Icons.close, size: 16),
                    label: const Text('Clear'),
                    onPressed: () => ref
                        .read(ideasControllerProvider.notifier)
                        .setFilter(
                          state.filter.copyWith(
                            clearPrompt: true,
                            clearModel: true,
                          ),
                        ),
                  ),
                ],
              ),
            ),
          if (state.error != null)
            Padding(
              padding: const EdgeInsets.all(AppSpacing.sm),
              child: Text(
                state.error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          Expanded(
            child: state.loading && state.items.isEmpty
                ? const Center(child: CircularProgressIndicator())
                : ListView.builder(
                    controller: _scrollController,
                    itemCount: state.items.length,
                    itemBuilder: (context, i) {
                      final idea = state.items[i];
                      return _IdeaCard(
                        idea: idea,
                        isAdmin: isAdmin,
                        selecting: _selecting,
                        selected: _selected.contains(idea.id),
                        onToggle: () => setState(() {
                          if (!_selected.remove(idea.id)) {
                            _selected.add(idea.id);
                          }
                        }),
                      );
                    },
                  ),
          ),
          // BUG.111: page navigation (backend always paginated; the UI
          // previously rendered no controls to leave page 1).
          if (state.pages > 1)
            IdeasPaginationBar(
              page: state.page,
              pages: state.pages,
              total: state.total,
              onPrevious: () => _goToPage(state.page - 1),
              onNext: () => _goToPage(state.page + 1),
            ),
          if (_selecting) _bulkBar(context, state),
        ],
      ),
    );
  }

  /// Bottom action bar for multi-select: change state for every selected
  /// idea in one request (server skips illegal transitions and reports them).
  Widget _bulkBar(BuildContext context, IdeasState state) {
    final targets = <String>{};
    for (final idea in state.items) {
      if (_selected.contains(idea.id)) {
        targets.addAll(allowedTransitions[idea.status] ?? const []);
      }
    }
    return Material(
      elevation: 8,
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.md,
            vertical: AppSpacing.sm,
          ),
          child: Row(
            children: [
              Expanded(child: Text('${_selected.length} selected')),
              FilledButton.icon(
                key: const Key('ideas_bulk_status'),
                icon: const Icon(Icons.swap_horiz, size: 18),
                label: const Text('Change status'),
                onPressed: _selected.isEmpty || targets.isEmpty
                    ? null
                    : () => _chooseBulkStatus(targets.toList()),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _chooseBulkStatus(List<String> targets) async {
    final count = _selected.length;
    final status = await showDialog<String>(
      context: context,
      builder: (ctx) => SimpleDialog(
        title: Text('Move $count idea${count == 1 ? '' : 's'} to…'),
        children: [
          for (final s in ideaStatuses.where(targets.contains))
            SimpleDialogOption(
              key: Key('bulk_status_$s'),
              onPressed: () => Navigator.of(ctx).pop(s),
              child: Text(s),
            ),
        ],
      ),
    );
    if (status == null || !mounted) return;

    final confirm = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Change status?'),
        content: Text(
          'Move $count selected idea${count == 1 ? '' : 's'} to $status?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('bulk_status_confirm'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Confirm'),
          ),
        ],
      ),
    );
    if (confirm != true || !mounted) return;

    final result = await ref
        .read(ideasControllerProvider.notifier)
        .bulkStatus(_selected.toList(), status);
    if (!mounted) return;
    if (result == null) {
      final reason = ref.read(ideasControllerProvider).error;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            reason == null || reason.isEmpty
                ? 'Could not change status'
                : 'Could not change status: $reason',
          ),
        ),
      );
      return;
    }
    final moved = result['moved'] ?? 0;
    final skipped = (result['skipped'] as List? ?? const []).length;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          'Moved $moved idea${moved == 1 ? '' : 's'} to $status'
          '${skipped > 0 ? ' · $skipped skipped (illegal transition)' : ''}',
        ),
      ),
    );
    setState(() {
      _selecting = false;
      _selected.clear();
    });
  }
}

class _IdeaCard extends ConsumerWidget {
  const _IdeaCard({
    required this.idea,
    required this.isAdmin,
    this.selecting = false,
    this.selected = false,
    this.onToggle,
  });

  final IdeaSummary idea;
  final bool isAdmin;
  final bool selecting;
  final bool selected;
  final VoidCallback? onToggle;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Card(
      margin: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.xs,
      ),
      child: ListTile(
        leading: selecting
            ? Checkbox(
                key: Key('idea_select_${idea.id}'),
                value: selected,
                onChanged: (_) => onToggle?.call(),
              )
            : null,
        selected: selecting && selected,
        title: Text(
          '${idea.referenceCode}: ${idea.promptTitle}',
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        subtitle: Wrap(
          spacing: AppSpacing.xs,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              (idea.summary ?? '').split('\n').take(2).join(' '),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.bodySmall,
            ),
            StatusPill(status: idea.status),
            // BUG.186: show the parent association on child ideas.
            if (idea.parentReferenceCode != null)
              ActionChip(
                key: Key('idea_parent_chip_${idea.id}'),
                visualDensity: VisualDensity.compact,
                label: Text(
                  'Child of ${idea.parentReferenceCode}: '
                  '${idea.parentTitle ?? ''}'.trim(),
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                onPressed: idea.parentId == null
                    ? null
                    : () => Navigator.of(context).pushNamed(
                        '/ideas/detail',
                        arguments: idea.parentId,
                      ),
              ),
            Text('💬 ${idea.commentCount}'),
            if (idea.analysisCount > 0)
              const SizedBox(
                width: 14,
                height: 14,
                child: Icon(Icons.analytics, size: 14),
              ),
            if (idea.analysisCount > 0)
              Text('Analysis (${idea.analysisCount})',
                  style: Theme.of(context).textTheme.bodySmall),
            if (idea.pendingRuns > 0)
              const SizedBox(
                width: 14,
                height: 14,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
            if (idea.pendingRuns > 0)
              Text('analyzing…',
                  style: Theme.of(context).textTheme.bodySmall),
          ],
        ),
        trailing: selecting
            ? null
            : Wrap(
                spacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  VoteControl(
                    idea: idea,
                    busy: false,
                    onVote: (d) => ref
                        .read(ideasControllerProvider.notifier)
                        .vote(idea.id, d),
                  ),
                  if (isAdmin)
                    PopupMenuButton<String>(
                      onSelected: (s) => _changeStatus(context, ref, s),
                      itemBuilder: (context) => [
                        for (final s
                            in allowedTransitions[idea.status] ?? <String>[])
                          PopupMenuItem(value: s, child: Text(s)),
                      ],
                    ),
                ],
              ),
        onTap: () async {
          if (selecting) {
            onToggle?.call();
            return;
          }
          await Navigator.of(
            context,
          ).pushNamed('/ideas/detail', arguments: idea.id);
          // A status/phase change or a secondary action in the detail page
          // must be visible the moment the user comes back.
          if (context.mounted) {
            await ref.read(ideasControllerProvider.notifier).load(fresh: true);
          }
        },
      ),
    );
  }

  Future<void> _changeStatus(
    BuildContext context,
    WidgetRef ref,
    String status,
  ) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Change status?'),
        content: Text('Move ${idea.referenceCode} to $status?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Confirm'),
          ),
        ],
      ),
    );
    if (confirm != true || !context.mounted) return;
    final ok = await ref
        .read(ideasControllerProvider.notifier)
        .changeStatus(idea.id, status);
    if (!ok && context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Illegal transition rejected')),
      );
    }
  }
}

/// Status pill shared by list, cards and detail (golden-tested).
class StatusPill extends StatelessWidget {
  const StatusPill({super.key, required this.status});

  final String status;

  @override
  Widget build(BuildContext context) {
    final color = AppColors.statusColor(status);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: 2,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Text(
        status,
        style: Theme.of(context).textTheme.labelSmall?.copyWith(
          color: color,
          fontWeight: FontWeight.bold,
        ),
      ),
    );
  }
}
