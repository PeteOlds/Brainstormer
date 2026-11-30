import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../pipeline/pipeline_status_provider.dart';
import '../providers.dart';
import '../theme/tokens.dart';

/// Bottom status strip shared by every routed page. Reads server-backed
/// status, so it survives navigation and a browser refresh.
class PipelineStatusBanner extends ConsumerWidget {
  const PipelineStatusBanner({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final status = ref.watch(pipelineStatusProvider);
    final snapshot = status.valueOrNull;
    if (snapshot == null || snapshot.isEmpty) return const SizedBox.shrink();

    final rows = <Widget>[
      for (final run in snapshot.ideaRuns)
        _IdeaRunRow(key: ValueKey('idea_${run.runId}'), run: run),
      for (final run in snapshot.releaseRuns)
        Padding(
          key: ValueKey('release_${run.releaseId}'),
          padding: const EdgeInsets.only(top: 2),
          child: Text(
            releasePipelineStatusLabel(run),
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ),
    ];

    return Container(
      key: const Key('pipeline_status_banner'),
      width: double.infinity,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.xs,
      ),
      color: Theme.of(context).colorScheme.primaryContainer,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                Icons.pending_actions,
                size: 14,
                color: Theme.of(context).colorScheme.onPrimaryContainer,
              ),
              const SizedBox(width: AppSpacing.xs),
              Text(
                'Pipeline activity',
                style: Theme.of(context).textTheme.labelSmall?.copyWith(
                      color: Theme.of(context).colorScheme.onPrimaryContainer,
                    ),
              ),
            ],
          ),
          ...rows,
        ],
      ),
    );
  }
}

/// One full run: a summary line that expands into its per-step timeline.
class _IdeaRunRow extends ConsumerStatefulWidget {
  const _IdeaRunRow({super.key, required this.run});

  final IdeaPipelineRun run;

  @override
  ConsumerState<_IdeaRunRow> createState() => _IdeaRunRowState();
}

class _IdeaRunRowState extends ConsumerState<_IdeaRunRow> {
  bool _expanded = false;
  bool _retrying = false;

  Future<void> _retry(PipelineStep step) async {
    setState(() => _retrying = true);
    try {
      await ref.read(apiClientProvider).post(
            '/api/v1/ideas/${widget.run.ideaId}/actions',
            body: {'action_type': step.actionType},
          );
      ref.invalidate(pipelineStatusProvider);
    } catch (_) {
      // The next poll will show the current server state; keep the row usable.
    } finally {
      if (mounted) setState(() => _retrying = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final run = widget.run;
    final palette = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        InkWell(
          onTap: () => setState(() => _expanded = !_expanded),
          child: Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  _expanded ? Icons.expand_less : Icons.expand_more,
                  size: 14,
                  color: palette.onPrimaryContainer,
                ),
                const SizedBox(width: AppSpacing.xs),
                Text(
                  ideaPipelineStatusLabel(run),
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
            ),
          ),
        ),
        if (_expanded) ...[
          for (final step in run.steps)
            Padding(
              padding: const EdgeInsets.only(left: 22, top: 2),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    step.status == 'SUCCESS'
                        ? Icons.check_circle_outline
                        : step.status == 'FAILED'
                            ? Icons.error_outline
                            : Icons.schedule,
                    size: 13,
                    color: palette.onPrimaryContainer,
                  ),
                  const SizedBox(width: 5),
                  Text(
                    '${step.label} · ${step.status.toLowerCase()}'
                    '${step.durationSeconds == null ? '' : ' · ${step.durationSeconds!.toStringAsFixed(1)}s'}',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                  if (step.status == 'FAILED' && !_retrying)
                    IconButton(
                      key: ValueKey('retry_${step.runId}'),
                      icon: const Icon(Icons.replay, size: 14),
                      tooltip: 'Retry ${step.label}',
                      onPressed: () => _retry(step),
                    ),
                ],
              ),
            ),
          if (run.error != null && run.error!.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(left: 22, top: 2),
              child: Text(
                run.error!,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context)
                    .textTheme
                    .bodySmall
                    ?.copyWith(color: palette.error),
              ),
            ),
        ],
      ],
    );
  }
}
