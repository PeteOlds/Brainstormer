import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/auth_helpers.dart';
import 'analysis_export_stub.dart'
    if (dart.library.html) 'analysis_export_web.dart';
import '../settings/oauth_linking_stub.dart'
    if (dart.library.html) '../settings/oauth_linking_web.dart';
import '../../core/widgets/markdown_body.dart';
import '../../core/widgets/pipeline_status_banner.dart';
import '../../core/widgets/site_header.dart';
import '../chat/chat_models.dart';

import '../../core/network/api_client.dart';
import '../../core/pipeline/pipeline_status_provider.dart';
import '../../core/providers.dart';
import '../../core/theme/tokens.dart';
import '../../core/utils/log_parser.dart';
import '../../core/utils/result_markdown.dart';
import '../chat/chat_repository.dart';
import 'friendly_errors.dart';
import 'idea_models.dart';
import 'ideas_controller.dart';
// (removed unused)
import 'widgets/comment_vote_control.dart';
import 'widgets/vote_control.dart';

final _detailProvider = FutureProvider.family<IdeaDetail, String>((
  ref,
  id,
) async {
  return ref.watch(ideasRepositoryProvider).detail(id);
});

final _commentsProvider = FutureProvider.family
    .autoDispose<List<IdeaComment>, ({String id, String? phase})>((
      ref,
      args,
    ) async {
      return ref
          .watch(ideasRepositoryProvider)
          .comments(args.id, phase: args.phase);
    });

final _chatSessionsProvider = FutureProvider.family
    .autoDispose<List<ChatSessionModel>, String>((ref, id) async {
      return ref.watch(chatRepositoryProvider).sessions(id);
    });

final _actionsProvider = FutureProvider.family
    .autoDispose<Map<String, dynamic>, String>((ref, id) async {
      return ref.watch(ideasRepositoryProvider).availableActions(id);
    });

/// Idea detail: overview, action result tabs, threaded comments with
/// phase filter, voting, admin status change, and the Chat tab.
class IdeaDetailPage extends ConsumerStatefulWidget {
  const IdeaDetailPage({super.key, required this.ideaId});

  final String ideaId;

  @override
  ConsumerState<IdeaDetailPage> createState() => _IdeaDetailPageState();
}

class _IdeaDetailPageState extends ConsumerState<IdeaDetailPage> {
  @override
  Widget build(BuildContext context) {
    // SiteHeader lives only once, inside _IdeaTabsWidget. This page just
    // hosts the tabs widget to avoid rendering the header twice (BUG.059).
    return _IdeaTabsWidget(ideaId: widget.ideaId);
  }
}

/// REQ.139: repair action shown only when generated-app checks failed.
class FixFailingTestsButton extends StatelessWidget {
  const FixFailingTestsButton({
    super.key,
    required this.busy,
    required this.repairing,
    required this.onPressed,
  });

  final bool busy;
  final bool repairing;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) => FilledButton(
    key: const Key('fix_failing_tests'),
    onPressed: busy ? null : onPressed,
    child: Text(repairing ? 'Queuing repair...' : 'Fix failing tests'),
  );
}

/// Applied build repairs (BUG.168). They are informational, not
/// outstanding warnings, and disappear once the build has been written.
class BuildRepairWarnings extends StatelessWidget {
  const BuildRepairWarnings({
    super.key,
    required this.written,
    required this.warnings,
  });

  final bool written;
  final List<String> warnings;

  @override
  Widget build(BuildContext context) {
    if (written || warnings.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.sm),
      child: Container(
        key: const Key('build_repair_warnings'),
        padding: const EdgeInsets.all(AppSpacing.sm),
        color: Colors.amber.shade50,
        child: Text(
          'Auto-repairs applied: ${warnings.join('; ')}',
          key: const Key('build_repair_warnings_text'),
          style: const TextStyle(fontSize: 12),
        ),
      ),
    );
  }
}

/// Full idea content on the Idea tab (BUG.162). The detail API returns
/// the raw content; list payloads only carry the 200-char excerpt. Long
/// content is previewed with a toggle so the action buttons stay visible.
class IdeaContentSection extends StatelessWidget {
  const IdeaContentSection({
    super.key,
    required this.content,
    required this.expanded,
    required this.onToggle,
  });

  final String content;
  final bool expanded;
  final VoidCallback onToggle;

  static const previewChars = 400;

  @override
  Widget build(BuildContext context) {
    final full = content.trim();
    if (full.isEmpty) {
      return Text('(no content)', style: Theme.of(context).textTheme.bodyLarge);
    }
    final needsToggle = full.length > previewChars;
    final shown = needsToggle && !expanded
        ? '${full.substring(0, previewChars)}…'
        : full;
    return Semantics(
      container: true,
      label: 'Idea content',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SelectableText(
            shown,
            key: const Key('idea_content'),
            style: Theme.of(context).textTheme.bodyLarge,
          ),
          if (needsToggle)
            TextButton(
              key: const Key('idea_content_toggle'),
              onPressed: onToggle,
              child: Text(expanded ? 'Show less' : 'Show full content'),
            ),
        ],
      ),
    );
  }
}

/// Heading for a similar-idea row (BUG.101, REQ.125):
/// `IDEA-1234: Prompt title (STATUS)`. The API (`Idea.to_dict`)
/// supplies `prompt_title`, not `title`.
String similarIdeaHeading(Map<String, dynamic> row) {
  final code = (row['reference_code'] ?? '').toString().trim();
  final title = (row['prompt_title'] ?? row['title'] ?? '').toString().trim();
  final status = (row['status'] ?? '').toString().trim().toUpperCase();
  final base = code.isNotEmpty && title.isNotEmpty
      ? '$code: $title'
      : (code.isNotEmpty ? code : title);
  return status.isNotEmpty && base.isNotEmpty ? '$base ($status)' : base;
}

/// Subtitle for a similar-idea row (BUG.101, REQ.125):
/// `Match: 85%\nCodePilot Navigator helps …` (content = API excerpt).
String similarIdeaSubtitle(Map<String, dynamic> row) {
  final summary = (row['summary'] ?? '').toString().trim();
  final score = ((row['similarity_score'] as num?)?.toDouble() ?? 0);
  final match = 'Match: ${(score * 100).round()}%';
  return summary.isNotEmpty ? '$match\n$summary' : match;
}

/// BUG.161: turn a failed Similar-ideas call into a plain-language line.
/// The old UI printed `ApiException(404): This idea has no embedding yet.
/// Try again later`, which looked like a crash to non-technical users.
String similarIdeasMessage(Object error) {
  if (error is ApiException && error.statusCode == 404) {
    return 'This idea is not indexed yet. Retry to generate its embedding.';
  }
  return 'Similar ideas are temporarily unavailable. Please try again.';
}

/// Canonical grouping order for secondary analyses (BUG.102), shared by
/// the selection buttons and the Analysis results tab. Mirrors
/// `ANALYSIS_GROUPS` in `app/services/secondary_actions.py`.
const analysisGroupOrder = <String>[
  'Idea Refinement & Definition',
  'Internal Capability & Business Model Viability',
  'Market & Competition',
  'Negative & Risk',
];

/// Fallback groups by action key, for payloads/results that carry no
/// registry `group` (e.g. stored ActionResults). Mirrors the registry.
const analysisGroupFallbacks = <String, String>{
  'REFINE': 'Idea Refinement & Definition',
  'USER_STORIES': 'Idea Refinement & Definition',
  'VALUE_PROPOSITION_CANVAS': 'Idea Refinement & Definition',
  'MOM_TEST': 'Idea Refinement & Definition',
  'VRIO': 'Internal Capability & Business Model Viability',
  'BUSINESS_MODEL_CANVAS': 'Internal Capability & Business Model Viability',
  'UNIT_ECONOMICS': 'Internal Capability & Business Model Viability',
  'SWOT': 'Internal Capability & Business Model Viability',
  'FEASIBILITY_SCORE': 'Internal Capability & Business Model Viability',
  'HYPOTHESIS_TEST': 'Internal Capability & Business Model Viability',
  'COMPETITORS': 'Market & Competition',
  'FIVE_FORCES': 'Market & Competition',
  'PESTEL': 'Market & Competition',
  'MARKET_SIZING': 'Market & Competition',
  'GTM_STRATEGY': 'Market & Competition',
  'THREE_CS': 'Market & Competition',
  'PRE_MORTEM': 'Negative & Risk',
  'REGULATORY': 'Negative & Risk',
  'RISK_REGISTER': 'Negative & Risk',
  'INVERSION': 'Negative & Risk',
};

/// Groups [items] by analysis group: the explicit [groupOf] value (the
/// registry group carried by the actions payload) wins, then the
/// fallback map, then 'Other analyses'. Within-group order is preserved.
Map<String, List<T>> groupAnalysisActions<T>(
  Iterable<T> items, {
  required String Function(T) keyOf,
  required String? Function(T) groupOf,
}) {
  final grouped = <String, List<T>>{};
  for (final item in items) {
    final group =
        groupOf(item) ??
        analysisGroupFallbacks[keyOf(item)] ??
        'Other analyses';
    grouped.putIfAbsent(group, () => <T>[]).add(item);
  }
  return grouped;
}

/// Present groups in canonical order, 'Other analyses' last.
List<String> orderedAnalysisGroups(Iterable<String> present) {
  final set = present.toSet();
  return [
    for (final group in analysisGroupOrder)
      if (set.contains(group)) group,
    if (set.contains('Other analyses')) 'Other analyses',
    // Unknown future groups keep their relative order rather than vanishing.
    for (final group in present)
      if (!analysisGroupOrder.contains(group) &&
          group != 'Other analyses' &&
          set.remove(group))
        group,
  ];
}

/// Analysis-tab row title (REQ.131): `Label v2 · provider · model
/// (current)`, omitting provider/model segments when absent.
String analysisTitle(ActionResult action, String label) {
  final title = StringBuffer('$label v${action.version}');
  final provider = (action.providerUsed ?? '').trim();
  if (provider.isNotEmpty) title.write(' · $provider');
  final model = (action.modelUsed ?? '').trim();
  if (model.isNotEmpty) title.write(' · $model');
  if (action.isCurrent) title.write(' (current)');
  return title.toString();
}

/// Guided-refine snapshot fields (label, structured-content key).
const refineSnapshotFields = <(String, String)>[
  ('Elevator pitch', 'elevator_pitch'),
  ('Target audience', 'target_audience'),
  ('Core value proposition', 'core_value_proposition'),
  ('Monetization strategy', 'monetization_strategy'),
];

/// Fields a refine snapshot would change on the idea (REQ.132):
/// snapshot key → new value, for non-empty snapshot values that differ
/// from the idea's current structured fields.
Map<String, String> refineSnapshotDiff(
  Map<String, dynamic> current,
  Map<String, dynamic> snapshot,
) {
  final diff = <String, String>{};
  for (final (_, key) in refineSnapshotFields) {
    final next = (snapshot[key] ?? '').toString().trim();
    final existing = (current[key] ?? '').toString().trim();
    if (next.isNotEmpty && next != existing) diff[key] = next;
  }
  return diff;
}

/// Stateful widget that manages its own TabController so tab selection
/// persists across detail provider rebuilds.
/// REQ.138: is the current artefact of `actionType` derived from an older
/// version of the idea? Staleness is computed on the server from IdeaEdit rows.
bool isActionStale(IdeaDetail detail, String actionType) => detail.actions.any(
      (a) => a.actionType == actionType && a.isCurrent && a.stale,
    );

/// REQ.138: non-blocking banner on a stale Brief/Design/Build version, with
/// a Regenerate action that produces a new current version.
class StaleArtefactBanner extends StatelessWidget {
  const StaleArtefactBanner({
    super.key,
    required this.actionKey,
    required this.label,
    required this.onRegenerate,
  });

  final String actionKey;
  final String label;
  final VoidCallback onRegenerate;

  @override
  Widget build(BuildContext context) {
    final keyName = actionKey.toLowerCase();
    return Card(
      key: Key('${keyName}_stale_banner'),
      color: Theme.of(context).colorScheme.errorContainer,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.sm),
        child: Row(
          children: [
            const Icon(Icons.warning_amber_rounded),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: Text(
                'Stale — based on an earlier version of this idea',
                key: Key('${keyName}_stale_text'),
                style: Theme.of(context).textTheme.bodyMedium,
              ),
            ),
            TextButton(
              key: Key('${keyName}_regenerate'),
              onPressed: onRegenerate,
              child: const Text('Regenerate'),
            ),
          ],
        ),
      ),
    );
  }
}

/// Shared heading shown at the top of every idea tab.
class IdeaHeading extends StatelessWidget {
  const IdeaHeading({super.key, required this.idea});

  final IdeaSummary idea;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.md,
        AppSpacing.sm,
        AppSpacing.md,
        0,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '${idea.referenceCode}: ${idea.promptTitle}',
            key: const Key('idea_consistent_heading'),
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          // BUG.186: child ideas carry their parent reference and title.
          if (idea.parentReferenceCode != null)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.xs),
              child: ActionChip(
                key: const Key('child_of_parent_chip'),
                label: Text(
                  'Child of ${idea.parentReferenceCode}: '
                  '${idea.parentTitle ?? ''}'.trim(),
                ),
                onPressed: idea.parentId == null
                    ? null
                    : () => Navigator.of(context).pushNamed(
                        '/ideas/detail',
                        arguments: idea.parentId,
                      ),
              ),
            ),
        ],
      ),
    );
  }
}

class _IdeaTabsWidget extends ConsumerStatefulWidget {
  final String ideaId;

  const _IdeaTabsWidget({required this.ideaId});

  @override
  ConsumerState<_IdeaTabsWidget> createState() => _IdeaTabsWidgetState();
}

class _IdeaTabsWidgetState extends ConsumerState<_IdeaTabsWidget>
    with SingleTickerProviderStateMixin {
  late TabController _tabs;
  IdeaDetail? _detail;
  bool _loading = true;
  String? _error;
  bool _bookmarked = false;
  // BUG.162: expandable full idea content on the Idea tab.
  bool _contentExpanded = false;
  bool _bookmarkBusy = false;
  String? _phaseFilter;
  final _commentDraft = TextEditingController();
  final _chatDraft = TextEditingController();
  bool _sendingChat = false;
  String _streamingChatText = '';
  bool _sendingVote = false;
  String? _commentSendingVoteId;
  Timer? _pollTimer;
  Timer? _scalePollTimer;
  String? _selectedBriefVersion;
  String? _selectedDesignVersion;
  String? _selectedBuildVersion;
  bool _testsRunning = false;
  bool _testsRepairing = false;
  bool _testsDiagnosing = false;
  int _testRunProgress = 0;
  String? _testsDiagnosis;
  String _testStatusFilter = 'all';
  final _newTestName = TextEditingController();
  String _newTestType = 'unit';
  String? _appLogs;
  bool _diagnosingApp = false;
  bool _writingBuild = false;
  Future<Map<String, dynamic>?>? _checklistStateFuture;
  Future<Map<String, dynamic>?>? _setupStatusFuture;
  List<Map<String, dynamic>> _similar = const [];
  bool _similarLoading = false;
  Object? _similarError;
  bool _similarEmbeddingPending = false;
  final _refineDraft = TextEditingController();
  bool _guidedRefineStarted = false;
  bool _guidedRefineBusy = false;
  List<Map<String, dynamic>> _refineMessages = const [];
  Map<String, dynamic>? _refineSnapshot;
  bool _refineApplying = false;
  String? _guidedRefineError;

  @override
  void initState() {
    super.initState();
    _tabs = TabController(length: 3, vsync: this);
    _loadDetail();
    ref.listen(_detailProvider(widget.ideaId), (prev, next) {
      next.whenData((detail) {
        if (mounted) {
          setState(() {
            _detail = detail;
            _checklistStateFuture = _loadChecklistState(detail);
          _setupStatusFuture = _loadSetupStatus();
            _setupStatusFuture = _loadSetupStatus();
            // REQ.132: seed the refine panel from the current REFINE
            // result so the snapshot card (and applied state) survive
            // a page reload.
            if (_refineSnapshot == null) {
              final refine = detail.actions
                  .where((a) => a.actionType == 'REFINE' && a.isCurrent)
                  .firstOrNull;
              if (refine?.output != null) _refineSnapshot = refine!.output;
            }
            if (prev?.valueOrNull?.idea.status != detail.idea.status) {
              _rebuildTabs(detail);
            }
            _managePoll(detail);
          });
        }
      });
    });
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _scalePollTimer?.cancel();
    _tabs.dispose();
    _commentDraft.dispose();
    _chatDraft.dispose();
    _refineDraft.dispose();
    _newTestName.dispose();
    super.dispose();
  }

  Future<void> _loadDetail() async {
    try {
      final detail = await ref
          .read(ideasRepositoryProvider)
          .detail(widget.ideaId);
      bool bookmarked = _bookmarked;
      try {
        bookmarked = await ref
            .read(ideasRepositoryProvider)
            .isBookmarked(widget.ideaId);
      } catch (_) {
        // Keep existing state if bookmark lookup fails.
      }
      if (mounted) {
        setState(() {
          _detail = detail;
          _checklistStateFuture = _loadChecklistState(detail);
          _bookmarked = bookmarked;
          _loading = false;
          _rebuildTabs(detail);
          _managePoll(detail);
          _manageScalePoll(detail);
          _loadSimilar(detail.idea.id);
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e.toString();
          _loading = false;
        });
      }
    }
  }

  Future<void> _toggleBookmark() async {
    if (_bookmarkBusy || _detail == null) return;
    setState(() => _bookmarkBusy = true);
    try {
      final repo = ref.read(ideasRepositoryProvider);
      if (_bookmarked) {
        await repo.unbookmarkIdea(_detail!.idea.id);
      } else {
        await repo.bookmarkIdea(_detail!.idea.id);
      }
      if (mounted) setState(() => _bookmarked = !_bookmarked);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Bookmark failed: ${friendlyError(e)}')));
      }
    } finally {
      if (mounted) setState(() => _bookmarkBusy = false);
    }
  }

  Future<void> _loadSimilar(String id) async {
    if (!mounted) return;
    setState(() {
      _similarLoading = true;
      _similarError = null;
      _similarEmbeddingPending = false;
    });
    try {
      final rows = await ref.read(ideasRepositoryProvider).similar(id);
      if (mounted) setState(() => _similar = rows);
    } catch (e) {
      if (!mounted) return;
      // BUG.161: a 404 means "not indexed yet", not a broken app. Never
      // print the raw ApiException at the user.
      if (e is ApiException && e.statusCode == 404) {
        setState(() {
          _similar = const [];
          _similarEmbeddingPending = true;
        });
      } else {
        setState(() => _similarError = e);
      }
    } finally {
      if (mounted) setState(() => _similarLoading = false);
    }
  }

  Future<void> _retryEmbedding(String id) async {
    try {
      await ref.read(ideasRepositoryProvider).reembed(id);
      await _loadSimilar(id);
    } catch (e) {
      if (mounted) {
        setState(() {
          _similarEmbeddingPending = false;
          _similarError = e;
        });
      }
    }
  }

  // ---------- Guided refine (REQ.124) ----------

  Future<void> _callGuidedRefine({
    String message = '',
    bool start = false,
    bool finalize = false,
  }) async {
    if (_guidedRefineBusy) return;
    if (mounted) {
      setState(() {
        _guidedRefineBusy = true;
        _guidedRefineError = null;
        if (message.isNotEmpty) {
          _refineMessages = [
            ..._refineMessages,
            {'role': 'user', 'content': message},
          ];
        }
      });
    }
    try {
      final data = await ref
          .read(ideasRepositoryProvider)
          .guidedRefine(
            widget.ideaId,
            message: message,
            start: start,
            finalize: finalize,
          );
      final reply = data['reply'];
      final replyText = reply is Map
          ? (reply['content']?.toString() ?? '')
          : '';
      final snapshot = data['snapshot'];
      if (mounted) {
        setState(() {
          _guidedRefineStarted = true;
          if (snapshot is Map<String, dynamic>) {
            _refineSnapshot = snapshot;
          } else if (replyText.isNotEmpty) {
            _refineMessages = [
              ..._refineMessages,
              {'role': 'assistant', 'content': replyText},
            ];
          }
        });
      }
    } catch (e) {
      if (mounted) setState(() => _guidedRefineError = e.toString());
    } finally {
      if (mounted) setState(() => _guidedRefineBusy = false);
    }
  }

  void _sendGuidedRefineAnswer() {
    final text = _refineDraft.text.trim();
    if (text.isEmpty || _guidedRefineBusy) return;
    _refineDraft.clear();
    _callGuidedRefine(message: text);
  }

  /// REQ.132: apply the refine snapshot's changed fields to the idea
  /// (audited PATCH merge), after a diff-confirm dialog.
  Future<void> _applyRefineSnapshot() async {
    final snapshot = _refineSnapshot;
    final detail = _detail;
    if (snapshot == null || detail == null || _refineApplying) return;
    final current = detail.idea.structuredContent;
    final diff = refineSnapshotDiff(current, snapshot);
    if (diff.isEmpty) return;
    final labels = {
      for (final (label, key) in refineSnapshotFields) key: label,
    };
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Apply refined snapshot?'),
        content: SizedBox(
          width: 480,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final entry in diff.entries) ...[
                Text(
                  labels[entry.key] ?? entry.key,
                  style: Theme.of(ctx).textTheme.titleSmall,
                ),
                Text(
                  'Now: ${(current[entry.key] ?? '—').toString()}',
                  style: Theme.of(ctx).textTheme.bodySmall,
                ),
                Text('Refined: ${entry.value}'),
                const SizedBox(height: AppSpacing.sm),
              ],
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Apply'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _refineApplying = true);
    try {
      await ref
          .read(ideasRepositoryProvider)
          .applyStructuredFields(widget.ideaId, diff);
      ref.invalidate(_detailProvider(widget.ideaId));
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Refined snapshot applied to this idea.'),
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Could not apply snapshot: ${friendlyError(e)}')));
      }
    } finally {
      if (mounted) setState(() => _refineApplying = false);
    }
  }

  bool get _fullPipelineRunning =>
      _detail?.runningActions.contains('FULL_PIPELINE') ?? false;

  void _managePoll(IdeaDetail detail) {
    if (detail.runningActions.isNotEmpty) {
      _pollTimer ??= Timer.periodic(
        const Duration(seconds: 5),
        (_) => _loadDetail(),
      );
    } else {
      _pollTimer?.cancel();
      _pollTimer = null;
    }
  }

  /// Refresh the Scale tab while it is open so a release pipeline's phase
  /// and counts keep moving without a manual reload.
  void _manageScalePoll(IdeaDetail detail) {
    _scalePollTimer?.cancel();
    if (detail.idea.status != 'SCALE' || detail.idea.parentId != null) return;
    _scalePollTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!mounted) return;
      final tabs = _buildTabs(_detail ?? detail);
      if (_tabs.index < tabs.length && tabs[_tabs.index].text == 'Scale') {
        unawaited(_loadDetail());
      }
    });
  }

  void _rebuildTabs(IdeaDetail detail) {
    final newCount = _tabCount(detail);
    if (newCount == _tabs.length) return;
    final oldIndex = _tabs.index;
    _tabs.dispose();
    _tabs = TabController(length: newCount, vsync: this);
    if (oldIndex < newCount) _tabs.index = oldIndex;
  }

  // Secondary (non-lifecycle) analyses.
  List<ActionResult> _secondaryAnalyses(IdeaDetail detail) {
    const lifecycle = {
      'PRD_DOC',
      'DESIGN_DOC',
      'BUILD_CODE',
      'BUILD_REVIEW',
      'REFINE',
      'FULL_PIPELINE',
    };
    return detail.actions
        .where((a) => !lifecycle.contains(a.actionType))
        .toList();
  }

  bool _hasResult(IdeaDetail detail, String type) =>
      detail.actions.any((a) => a.actionType == type) ||
      detail.runningActions.contains(type) ||
      detail.actionFailures.any((f) => f.actionType == type);

  /// Persistent tab marker (REQ.135 / BUG.191): running, failed or stale.
  String _tabMarker(IdeaDetail detail, String type) {
    if (detail.runningActions.contains(type)) return ' ⟳';
    if (detail.actionFailures.any(
      (f) => f.actionType == type && !f.hasCurrentResult,
    )) {
      return ' !';
    }
    return isActionStale(detail, type) ? ' •' : '';
  }

  Widget _runningBanner(IdeaDetail detail) {
    if (detail.runningActions.isEmpty) return const SizedBox.shrink();
    final busy = detail.runningActions.join(', ');
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Container(
        key: const Key('idea_running_indicator'),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: AppSpacing.xs,
        ),
        decoration: BoxDecoration(
          color: Colors.blue.shade50,
          border: Border.all(color: Colors.blue.shade200),
          borderRadius: BorderRadius.circular(8),
        ),
        child: Row(
          children: [
            const SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: Text(
                'Working on it ($busy) — this can take several minutes. '
                'This page updates automatically.',
                style: const TextStyle(fontSize: 12),
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// Plain-language failure with a one-click retry (BUG.191).
  ///
  /// IDEA-5799: when a current, non-stale artefact already exists (e.g. a
  /// healthy written build), a later interrupted rebuild is shown as a calm
  /// note rather than "Build did not finish" with a prominent Retry button.
  Widget? _actionFailureCard(IdeaDetail detail, String actionType, String label) {
    final failure = detail.actionFailures
        .where((f) => f.actionType == actionType)
        .firstOrNull;
    if (failure == null) return null;
    final current = detail.actions
        .where((a) => a.actionType == actionType && a.isCurrent)
        .firstOrNull;
    final healthyCurrent = failure.hasCurrentResult &&
        (current == null || !current.stale) &&
        (failure.currentVerified || !isActionStale(detail, actionType));
    if (healthyCurrent) {
      final versionText = failure.currentVersion != null
          ? ' v${failure.currentVersion}'
          : '';
      return Container(
        key: Key('action_interrupted_note_$actionType'),
        margin: const EdgeInsets.only(bottom: AppSpacing.sm),
        padding: const EdgeInsets.all(AppSpacing.sm),
        decoration: BoxDecoration(
          color: Colors.amber.shade50,
          border: Border.all(color: Colors.amber.shade300),
          borderRadius: BorderRadius.circular(8),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'A later rebuild was interrupted',
              style: const TextStyle(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              'Your current $label$versionText is still available'
              '${failure.currentVerified ? ' and verified healthy' : ''}. '
              '${failure.error}',
            ),
          ],
        ),
      );
    }
    return Container(
      key: Key('action_failure_$actionType'),
      margin: const EdgeInsets.only(bottom: AppSpacing.sm),
      padding: const EdgeInsets.all(AppSpacing.sm),
      decoration: BoxDecoration(
        color: Colors.red.shade50,
        border: Border.all(color: Colors.red.shade300),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '$label did not finish',
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(failure.error),
          const SizedBox(height: AppSpacing.xs),
          TextButton.icon(
            key: Key('action_retry_$actionType'),
            icon: const Icon(Icons.refresh, size: 16),
            label: const Text('Try again'),
            onPressed: () => _regenerateAction(actionType, label),
          ),
        ],
      ),
    );
  }

  /// Non-blocking warning on a stale Brief/Design/Build version. All existing
  /// actions (View, Confirm, Start) remain enabled.
  Widget? _staleBanner(ActionResult? selected, String actionKey, String label) {
    if (selected == null || !selected.stale) return null;
    return StaleArtefactBanner(
      actionKey: actionKey,
      label: label,
      onRegenerate: () => _regenerateAction(actionKey, label),
    );
  }

  Future<void> _regenerateAction(String key, String label) async {
    try {
      await ref.read(ideasRepositoryProvider).runAction(widget.ideaId, key);
      ref.invalidate(_actionsProvider(widget.ideaId));
      await _loadDetail();
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$label started.')));
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  int _tabCount(IdeaDetail detail) {
    int count = 1; // Idea
    if (_secondaryAnalyses(detail).isNotEmpty) count++; // Analysis
    if (_hasResult(detail, 'PRD_DOC')) count++; // Brief
    if (_hasResult(detail, 'DESIGN_DOC')) count++; // Design
    if (_hasResult(detail, 'BUILD_CODE')) {
      count++; // Build
      count++; // Tests
    }
    if (detail.idea.status == 'SCALE' && detail.idea.parentId == null) {
      count++; // Scale
    }
    count++; // Chat
    return count;
  }

  List<Tab> _buildTabs(IdeaDetail detail) {
    final tabs = <Tab>[const Tab(text: 'Idea')];
    if (_secondaryAnalyses(detail).isNotEmpty) {
      tabs.add(const Tab(text: 'Analysis'));
    }
    if (_hasResult(detail, 'PRD_DOC')) {
      tabs.add(Tab(text: 'Brief${_tabMarker(detail, 'PRD_DOC')}'));
    }
    if (_hasResult(detail, 'DESIGN_DOC')) {
      tabs.add(Tab(text: 'Design${_tabMarker(detail, 'DESIGN_DOC')}'));
    }
    if (_hasResult(detail, 'BUILD_CODE')) {
      tabs.add(Tab(text: 'Build${_tabMarker(detail, 'BUILD_CODE')}'));
      tabs.add(const Tab(text: 'Tests'));
    }
    if (detail.idea.status == 'SCALE' && detail.idea.parentId == null) {
      tabs.add(const Tab(text: 'Scale'));
    }
    tabs.add(const Tab(text: 'Chat'));
    return tabs;
  }

  List<Widget> _buildViews(IdeaDetail detail, bool isAdmin) {
    Widget withHeading(Widget view) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        IdeaHeading(idea: detail.idea),
        _runningBanner(detail),
        Expanded(child: view),
      ],
    );
    final views = <Widget>[withHeading(_overviewTab(context, detail, isAdmin))];
    if (_secondaryAnalyses(detail).isNotEmpty) {
      views.add(withHeading(_analysisTab(context, detail)));
    }
    if (_hasResult(detail, 'PRD_DOC')) {
      views.add(withHeading(_briefTab(context, detail)));
    }
    if (_hasResult(detail, 'DESIGN_DOC')) {
      views.add(withHeading(_designTab(context, detail)));
    }
    if (_hasResult(detail, 'BUILD_CODE')) {
      views.add(withHeading(_buildTab(context, detail)));
      views.add(withHeading(_testsTab(context, detail)));
    }
    if (detail.idea.status == 'SCALE' && detail.idea.parentId == null) {
      views.add(withHeading(_scaleTab(context, detail, isAdmin)));
    }
    views.add(withHeading(_chatTab(context, detail)));
    return views;
  }

  @override
  Widget build(BuildContext context) {
    if (_loading) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    if (_error != null || _detail == null) {
      return Scaffold(
        body: Center(child: Text('Failed to load: ${friendlyError(_error!)}')),
      );
    }
    final detail = _detail!;
    final user = ref.watch(currentUserProvider);
    final isAdmin = currentUserIsAdmin(user);
    return Scaffold(
      appBar: PreferredSize(
        preferredSize: const Size.fromHeight(104),
        child: Column(
          children: [
            SiteHeader(title: 'Brainstormer'),
            TabBar(controller: _tabs, tabs: _buildTabs(detail)),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tabs,
        children: _buildViews(detail, isAdmin),
      ),
      bottomNavigationBar: const PipelineStatusBanner(),
    );
  }

  // ---------- Overview ----------

  Widget _overviewTab(BuildContext context, IdeaDetail detail, bool isAdmin) {
    final idea = detail.idea;
    final pipelineRuns =
        ref.watch(pipelineStatusProvider).valueOrNull?.ideaRuns ?? const [];
    final pipelineBusy = pipelineRuns.any(
      (r) =>
          r.ideaId == idea.id &&
          ['PENDING', 'RUNNING'].contains(r.status.toUpperCase()),
    );
    // The current status is always shown as the default selection; the
    // remaining entries are the admin-legal transition targets.
    final statusMoves = (allowedTransitions[idea.status] ?? const <String>[])
        .where((s) => s != idea.status)
        .toList();
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        _createAppChecklist(detail),
        const SizedBox(height: AppSpacing.sm),
        _gettingStartedCard(),
        const SizedBox(height: AppSpacing.sm),
        IdeaContentSection(
          content: idea.content ?? idea.summary ?? '',
          expanded: _contentExpanded,
          onToggle: () => setState(() => _contentExpanded = !_contentExpanded),
        ),
        if (isAdmin)
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              key: const Key('idea_edit_title'),
              icon: const Icon(Icons.edit, size: 18),
              label: const Text('Edit title'),
              onPressed: () => _editTitle(idea),
            ),
          ),
        const SizedBox(height: AppSpacing.md),
        Row(
          children: [
            VoteControl(
              idea: idea,
              busy: _sendingVote,
              onVote: (d) => _vote(idea.id, d),
            ),
            const SizedBox(width: AppSpacing.sm),
            IconButton(
              key: const Key('idea_bookmark_toggle'),
              tooltip: _bookmarked ? 'Remove bookmark' : 'Bookmark',
              onPressed: _bookmarkBusy ? null : _toggleBookmark,
              icon: Icon(_bookmarked ? Icons.bookmark : Icons.bookmark_border),
            ),
            if (isAdmin &&
                idea.status != 'DROP' &&
                idea.status != 'ARCHIVE' &&
                idea.status != 'FREEZE') ...[
              const SizedBox(width: AppSpacing.md),
              if (_fullPipelineRunning || pipelineBusy)
                const Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                    SizedBox(width: AppSpacing.sm),
                    Text('Pipeline running...'),
                  ],
                )
              else
                FilledButton.icon(
                  key: const Key('idea_run_full'),
                  onPressed: () => _runFull(idea.id),
                  icon: const Icon(Icons.play_arrow),
                  label: const Text('Run full pipeline'),
                ),
            ],
          ],
        ),
        const SizedBox(height: AppSpacing.md),
        // Status change
        if (isAdmin)
          Row(
            children: [
              const Text('Status: '),
              DropdownButton<String>(
                value: idea.status,
                items: [
                  for (final s in [idea.status, ...statusMoves])
                    DropdownMenuItem(value: s, child: Text(s)),
                ],
                onChanged: (s) {
                  if (s != null && s != idea.status) _changeStatus(idea.id, s);
                },
              ),
            ],
          ),
        const SizedBox(height: AppSpacing.md),
        _actionsSection(context),
        const SizedBox(height: AppSpacing.md),
        _guidedRefineSection(context),
        const SizedBox(height: AppSpacing.md),
        _similarIdeasSection(context),
        const SizedBox(height: AppSpacing.md),
        Text('Comments', style: Theme.of(context).textTheme.titleMedium),
        _commentsList(),
      ],
    );
  }

  // ---------- Brief / Design ----------

  Widget _briefTab(BuildContext context, IdeaDetail detail) {
    final briefResults = detail.actions
        .where((a) => a.actionType == 'PRD_DOC')
        .toList();
    final isRunning = detail.runningActions.contains('PRD_DOC');
    final current = briefResults.isNotEmpty ? briefResults.first : null;
    final selectedVer = _selectedBriefVersion ?? (current?.version.toString());
    final selected =
        briefResults
            .where((r) => r.version.toString() == selectedVer)
            .firstOrNull ??
        current;
    final staleBanner = _staleBanner(selected, 'PRD_DOC', 'Brief');
    final briefFailureCard = _actionFailureCard(detail, 'PRD_DOC', 'Brief');
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        Row(
          children: [
            Text('Brief', style: Theme.of(context).textTheme.headlineSmall),
            const Spacer(),
            if (briefResults.length > 1)
              DropdownButton<String>(
                value: selectedVer,
                items: briefResults
                    .map(
                      (r) => DropdownMenuItem(
                        value: r.version.toString(),
                        child: Text(
                          'v${r.version}${r.isCurrent ? ' (current)' : ''}',
                        ),
                      ),
                    )
                    .toList(),
                onChanged: (v) => setState(() => _selectedBriefVersion = v),
              ),
          ],
        ),
        const SizedBox(height: AppSpacing.md),
        if (staleBanner != null) ...[
          staleBanner,
          const SizedBox(height: AppSpacing.sm),
        ],
        if (briefFailureCard != null) ...[
          briefFailureCard,
          const SizedBox(height: AppSpacing.sm),
        ],
        if (isRunning)
          const Row(
            children: [
              SizedBox(
                width: 16,
                height: 16,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
              SizedBox(width: AppSpacing.sm),
              Text('Running...'),
            ],
          )
        else if (briefResults.isEmpty)
          Text('No brief yet. Run "Brief" from the actions section.'),
        if (selected != null) ...[
          Card(
            child: ListTile(
              title: Text('Brief v${selected.version}'),
              subtitle: Text(_analysisSummary(selected.output)),
              onTap: () => _showAnalysis(context, selected),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          Row(
            children: [
              TextButton(
                onPressed: () => _showAnalysis(context, selected),
                child: const Text('View details'),
              ),
              TextButton(
                onPressed: () => _copyAction(selected),
                child: const Text('Copy MD'),
              ),
            ],
          ),
        ],
        const SizedBox(height: AppSpacing.md),
        _actionsSection(context),
      ],
    );
  }

  Widget _designTab(BuildContext context, IdeaDetail detail) {
    final designResults = detail.actions
        .where((a) => a.actionType == 'DESIGN_DOC')
        .toList();
    final isRunning = detail.runningActions.contains('DESIGN_DOC');
    final current = designResults.isNotEmpty ? designResults.first : null;
    final selectedVer = _selectedDesignVersion ?? (current?.version.toString());
    final selected =
        designResults
            .where((r) => r.version.toString() == selectedVer)
            .firstOrNull ??
        current;
    final staleBanner = _staleBanner(selected, 'DESIGN_DOC', 'Design');
    final designFailureCard = _actionFailureCard(detail, 'DESIGN_DOC', 'Design');
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        Row(
          children: [
            Text('Design', style: Theme.of(context).textTheme.headlineSmall),
            const Spacer(),
            if (designResults.length > 1)
              DropdownButton<String>(
                value: selectedVer,
                items: designResults
                    .map(
                      (r) => DropdownMenuItem(
                        value: r.version.toString(),
                        child: Text(
                          'v${r.version}${r.isCurrent ? ' (current)' : ''}',
                        ),
                      ),
                    )
                    .toList(),
                onChanged: (v) => setState(() => _selectedDesignVersion = v),
              ),
          ],
        ),
        const SizedBox(height: AppSpacing.md),
        if (staleBanner != null) ...[
          staleBanner,
          const SizedBox(height: AppSpacing.sm),
        ],
        if (designFailureCard != null) ...[
          designFailureCard,
          const SizedBox(height: AppSpacing.sm),
        ],
        if (isRunning)
          const Row(
            children: [
              SizedBox(
                width: 16,
                height: 16,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
              SizedBox(width: AppSpacing.sm),
              Text('Running...'),
            ],
          )
        else if (designResults.isEmpty)
          Text('No design yet. Run "Design" from the actions section.'),
        if (selected != null) ...[
          Card(
            child: ListTile(
              title: Text('Design v${selected.version}'),
              subtitle: Text(_analysisSummary(selected.output)),
              onTap: () => _showAnalysis(context, selected),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          Row(
            children: [
              TextButton(
                onPressed: () => _showAnalysis(context, selected),
                child: const Text('View details'),
              ),
              TextButton(
                onPressed: () => _copyAction(selected),
                child: const Text('Copy MD'),
              ),
            ],
          ),
        ],
        const SizedBox(height: AppSpacing.md),
        _actionsSection(context),
      ],
    );
  }

  // ---------- Build ----------

  Widget _buildTab(BuildContext context, IdeaDetail detail) {
    final buildResults = detail.actions
        .where((a) => a.actionType == 'BUILD_CODE')
        .toList();
    final isRunning = detail.runningActions.contains('BUILD_CODE');
    final current = buildResults.isNotEmpty ? buildResults.first : null;
    final selectedVer = _selectedBuildVersion ?? (current?.version.toString());
    final selected =
        buildResults
            .where((r) => r.version.toString() == selectedVer)
            .firstOrNull ??
        current;
    final runbook = selected?.output?['runbook'] as Map<String, dynamic>?;
    final written = selected?.output?['written'] == true;
    final buildPreview = selected?.output?['output']?['files'] as List?;
    final staleBanner = _staleBanner(selected, 'BUILD_CODE', 'Build');
    final buildFailureCard = _actionFailureCard(detail, 'BUILD_CODE', 'Build');
    final auditFailureCard =
        _actionFailureCard(detail, 'BUILD_AUDIT', 'Audit check');
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        Row(
          children: [
            Text('Build', style: Theme.of(context).textTheme.headlineSmall),
            const Spacer(),
            if (buildResults.length > 1)
              DropdownButton<String>(
                value: selectedVer,
                items: buildResults
                    .map(
                      (r) => DropdownMenuItem(
                        value: r.version.toString(),
                        child: Text(
                          'v${r.version}${r.isCurrent ? ' (current)' : ''}',
                        ),
                      ),
                    )
                    .toList(),
                onChanged: (v) => setState(() => _selectedBuildVersion = v),
              ),
            if (selected != null &&
                current != null &&
                selected.version != current.version) ...[
              const SizedBox(width: AppSpacing.xs),
              TextButton(
                key: const Key('compare_build_versions'),
                onPressed: () => _showBuildDiff(
                  context,
                  detail.idea.id,
                  selected.version,
                  current.version,
                ),
                child: const Text('Compare'),
              ),
              if (selected.output?['written'] == true)
                TextButton(
                  key: const Key('restore_build_version'),
                  onPressed: () =>
                      _promoteBuild(context, detail.idea.id, selected.version),
                  child: const Text('Restore'),
                ),
            ],
          ],
        ),
        const SizedBox(height: AppSpacing.md),
        if (staleBanner != null) ...[
          staleBanner,
          const SizedBox(height: AppSpacing.sm),
        ],
        if (buildFailureCard != null) ...[
          buildFailureCard,
          const SizedBox(height: AppSpacing.sm),
        ],
        if (auditFailureCard != null) ...[
          auditFailureCard,
          const SizedBox(height: AppSpacing.sm),
        ],
        if (isRunning)
          const Row(
            children: [
              SizedBox(
                width: 16,
                height: 16,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
              SizedBox(width: AppSpacing.sm),
              Text('Running...'),
            ],
          ),
        if (buildResults.isEmpty && !isRunning)
          Text('No build results yet. Run "Build" from the actions section.'),
        if (selected != null) ...[
          Card(
            child: ListTile(
              title: Text('Build v${selected.version}'),
              subtitle: Text(
                'Target: ${selected.output?['target_name'] ?? 'N/A'}\nURL: ${selected.output?['app_url'] ?? 'N/A'}',
              ),
              isThreeLine: true,
              onTap: () => _showAnalysis(context, selected),
            ),
          ),
          if (selected.output?['written'] != true &&
              buildPreview != null &&
              buildPreview.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.md),
            Container(
              padding: const EdgeInsets.all(AppSpacing.sm),
              decoration: BoxDecoration(
                color: Colors.amber.shade50,
                border: Border.all(color: Colors.amber.shade300),
                borderRadius: BorderRadius.circular(8),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Build preview — files to write',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  Text(
                    'Target: ${selected.output?['target_name'] ?? 'unknown'} · nothing written yet',
                    style: const TextStyle(fontSize: 12),
                  ),
                  if (selected.output?['audit_findings'] is Map)
                    _auditFindingsCard(
                      Map<String, dynamic>.from(
                        selected.output!['audit_findings'] as Map,
                      ),
                      blocked: selected.output?['audit_blocked'] == true,
                    ),
                  ...buildPreview.map(
                    (f) => Text(
                      '${f['path']} (${(f['content'] as String?)?.length ?? 0} chars)',
                      style: const TextStyle(
                        fontFamily: 'monospace',
                        fontSize: 12,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
          if (selected.output?['written'] != true) ...[
            const SizedBox(height: AppSpacing.sm),
            Builder(
              builder: (context) {
                // BUG.124: a broken/unwritable preview must say why instead
                // of leaving a button that silently does nothing.
                final files = selected.output?['files'];
                final findings = selected.output?['audit_findings'];
                final verdict = findings is Map ? findings['verdict'] : null;
                final blocked = selected.output?['audit_blocked'] == true ||
                    verdict == 'block' ||
                    verdict == 'unavailable';
                final auditRunning =
                    detail.runningActions.contains('BUILD_AUDIT');
                final valid = files is List &&
                    files.isNotEmpty &&
                    !blocked &&
                    !auditRunning &&
                    !_writingBuild;
                final reason = _writingBuild
                    ? 'Writing files…'
                    : auditRunning
                        ? 'Checking the build…'
                        : !valid
                            ? (verdict == 'unavailable'
                                ? 'Audit check did not finish — try again.'
                                : blocked
                                    ? 'Blocked by audit — rebuild to fix the findings.'
                                    : 'No preview files to write — run Build first.')
                            : 'Write files';
                return Tooltip(
                  message: valid ? '' : reason,
                  child: FilledButton(
                    key: const Key('build_write_files'),
                    onPressed: valid
                        ? () => _writeBuildFiles(detail.idea.id, selected)
                        : null,
                    child: Text(reason),
                  ),
                );
              },
            ),
          ],
          if (selected.output?['dependency_warnings'] is List &&
              (selected.output!['dependency_warnings'] as List).isNotEmpty)
            BuildRepairWarnings(
              written: selected.output?['written'] == true,
              warnings: List<String>.from(
                (selected.output!['dependency_warnings'] as List).map(
                  (w) => w.toString(),
                ),
              ),
            ),
          if (selected.output?['write_report'] != null) ...[
            const SizedBox(height: AppSpacing.md),
            Text('Write report', style: Theme.of(context).textTheme.titleSmall),
            Text(selected.output!['write_report'].toString()),
          ],
        ],
        if (selected != null) ...[
          const SizedBox(height: AppSpacing.md),
          Text('Write report', style: Theme.of(context).textTheme.titleSmall),
          const SizedBox(height: AppSpacing.xs),
          Text('Written: ${written ? "yes" : "preview only"}'),
          if (selected.output?['write_report'] != null)
            Text(selected.output!['write_report'].toString()),
        ],
        if (runbook != null) ...[
          const SizedBox(height: AppSpacing.md),
          Text('How to run', style: Theme.of(context).textTheme.titleSmall),
          const SizedBox(height: AppSpacing.xs),
          _copyableLine(
            context,
            'Setup',
            (runbook['setup_argv'] as List?)?.join(' ') ?? '',
          ),
          _copyableLine(
            context,
            'Run',
            (runbook['run_argv'] as List?)?.join(' ') ?? '',
          ),
          _copyableLine(
            context,
            'Workdir',
            runbook['workdir']?.toString() ?? '',
          ),
          _copyableLine(context, 'Port', runbook['port']?.toString() ?? ''),
        ],
        const SizedBox(height: AppSpacing.md),
        _documentsSection(context, detail.idea.id),
        const SizedBox(height: AppSpacing.md),
        _verificationSection(context, detail.idea.id),
        const SizedBox(height: AppSpacing.md),
        _managedAppSection(context, detail),
        const SizedBox(height: AppSpacing.md),
        _actionsSection(context),
      ],
    );
  }

  // ---------- Tests ----------

  Widget _testsTab(BuildContext context, IdeaDetail detail) {
    return FutureBuilder<Map<String, dynamic>>(
      future: _loadTestsAndSummary(detail.idea.id),
      builder: (ctx, snap) {
        final data = snap.data ?? const {};
        final tests = (data['tests'] as List? ?? const [])
            .whereType<Map<String, dynamic>>()
            .toList();
        final summary = (data['summary'] as Map<String, dynamic>?) ?? const {};
        final counts = (summary['counts'] as Map<String, dynamic>?) ?? const {};
        final filtered = tests.where((t) {
          if (_testStatusFilter == 'all') return true;
          return (t['status']?.toString() ?? '') == _testStatusFilter;
        }).toList();
        final manualPending = tests
            .where(
              (t) =>
                  t['test_type'] == 'manual' &&
                  (t['status']?.toString() ?? '') != 'passed',
            )
            .length;
        final autoPassed = tests
            .where(
              (t) =>
                  t['test_type'] != 'manual' &&
                  (t['status']?.toString() ?? '') == 'passed',
            )
            .length;
        final autoTotal = tests.where((t) => t['test_type'] != 'manual').length;
        final releaseReady =
            autoTotal > 0 && autoPassed == autoTotal && manualPending == 0;
        return ListView(
          padding: const EdgeInsets.all(AppSpacing.md),
          children: [
            Text('Tests', style: Theme.of(context).textTheme.headlineSmall),
            const SizedBox(height: AppSpacing.md),
            // Summary stats
            Wrap(
              spacing: AppSpacing.md,
              children: [
                Text('${summary['total'] ?? tests.length} tests'),
                Text(
                  '${counts['passed'] ?? 0} passed',
                  style: const TextStyle(color: Colors.green),
                ),
                Text(
                  '${counts['failed'] ?? 0} failed',
                  style: const TextStyle(color: Colors.red),
                ),
                Text('${counts['not_run'] ?? 0} not run'),
                if (summary['coverage_pct'] != null)
                  Text(
                    'coverage ${(summary['coverage_pct'] as num).toStringAsFixed(0)}%',
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            // Release ready indicator
            Container(
              padding: const EdgeInsets.all(AppSpacing.sm),
              decoration: BoxDecoration(
                color: releaseReady
                    ? Colors.green.shade50
                    : Colors.amber.shade50,
                border: Border.all(
                  color: releaseReady
                      ? Colors.green.shade300
                      : Colors.amber.shade300,
                ),
                borderRadius: BorderRadius.circular(8),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    releaseReady ? 'Ready to release' : 'Not ready to release',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  if (manualPending > 0)
                    Text(
                      'Manual checks: $manualPending still need your verification',
                    ),
                  if (!releaseReady && autoTotal > autoPassed)
                    Text('Automated checks: $autoPassed/$autoTotal passed'),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            // Run / diagnose buttons
            Wrap(
              spacing: AppSpacing.sm,
              children: [
                FilledButton(
                  onPressed: _testsRunning
                      ? null
                      : () => _runIdeaTests(detail.idea.id, const []),
                  child: Text(
                    _testsRunning ? 'Running tests...' : 'Run all tests',
                  ),
                ),
                FilledButton.tonal(
                  onPressed: _testsRunning
                      ? null
                      : () => _runIdeaTests(
                          detail.idea.id,
                          _selectedTestIds.toList(),
                        ),
                  child: const Text('Run selected'),
                ),
                FilledButton.tonal(
                  onPressed: _testsDiagnosing
                      ? null
                      : () => _diagnoseTests(detail.idea.id),
                  child: Text(
                    _testsDiagnosing ? 'Diagnosing...' : 'Diagnose failures',
                  ),
                ),
                if ((counts['failed'] ?? 0) > 0)
                  FixFailingTestsButton(
                    busy: _testsRunning || _testsRepairing,
                    repairing: _testsRepairing,
                    onPressed: () => _repairFailingTests(detail.idea.id),
                  ),
              ],
            ),
            if (_testsRunning)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.sm),
                child: LinearProgressIndicator(value: _testRunProgress / 100.0),
              ),
            if (_testsDiagnosis != null)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.sm),
                child: Text(
                  _testsDiagnosis!,
                  style: const TextStyle(fontSize: 12),
                ),
              ),
            const SizedBox(height: AppSpacing.sm),
            // Filter buttons
            Wrap(
              spacing: AppSpacing.xs,
              children: [
                for (final f in [
                  'all',
                  'passed',
                  'failed',
                  'not_run',
                  'skipped',
                ])
                  OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      backgroundColor: _testStatusFilter == f
                          ? Colors.indigo
                          : null,
                    ),
                    onPressed: () => setState(() => _testStatusFilter = f),
                    child: Text(
                      f.replaceAll('_', ' '),
                      style: TextStyle(
                        color: _testStatusFilter == f ? Colors.white : null,
                      ),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            // Add test
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _newTestName,
                    decoration: const InputDecoration(hintText: 'Test name'),
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                DropdownButton<String>(
                  value: _newTestType,
                  items: ['unit', 'integration', 'e2e', 'manual', 'performance']
                      .map((t) => DropdownMenuItem(value: t, child: Text(t)))
                      .toList(),
                  onChanged: (v) {
                    if (v != null) setState(() => _newTestType = v);
                  },
                ),
                const SizedBox(width: AppSpacing.sm),
                FilledButton(
                  onPressed: () => _addTest(detail.idea.id),
                  child: const Text('Add'),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            if (tests.isEmpty)
              const Text(
                'No tests recorded yet. Run a build to generate them, or add one manually.',
              ),
            if (filtered.isEmpty && tests.isNotEmpty)
              const Text('No tests match this filter.'),
            // Test table
            if (filtered.isNotEmpty)
              DataTable(
                columns: const [
                  DataColumn(label: Text('')),
                  DataColumn(label: Text('Name')),
                  DataColumn(label: Text('Type')),
                  DataColumn(label: Text('Status')),
                  DataColumn(label: Text('')),
                ],
                rows: filtered.map((t) {
                  final testId = t['id']?.toString() ?? '';
                  return DataRow(
                    cells: [
                      DataCell(
                        Checkbox(
                          value: _selectedTestIds.contains(testId),
                          onChanged: (v) {
                            setState(() {
                              if (v == true) {
                                _selectedTestIds.add(testId);
                              } else {
                                _selectedTestIds.remove(testId);
                              }
                            });
                          },
                        ),
                      ),
                      DataCell(Text(t['name']?.toString() ?? '')),
                      DataCell(Text(t['test_type']?.toString() ?? '')),
                      DataCell(
                        DropdownButton<String>(
                          value: t['status']?.toString() ?? 'not_run',
                          items: ['not_run', 'passed', 'failed', 'skipped']
                              .map(
                                (s) =>
                                    DropdownMenuItem(value: s, child: Text(s)),
                              )
                              .toList(),
                          onChanged: (v) {
                            if (v != null) {
                              _updateTestStatus(detail.idea.id, testId, v);
                            }
                          },
                        ),
                      ),
                      DataCell(
                        Row(
                          children: [
                            if (t['last_run_output'] != null)
                              TextButton(
                                onPressed: () => _showTestDetails(t),
                                child: const Text('Details'),
                              ),
                            TextButton(
                              onPressed: () =>
                                  _rerunTest(detail.idea.id, testId),
                              child: const Text('Rerun'),
                            ),
                            TextButton(
                              onPressed: () =>
                                  _deleteTest(detail.idea.id, testId),
                              child: const Text('Delete'),
                            ),
                          ],
                        ),
                      ),
                    ],
                  );
                }).toList(),
              ),
            const SizedBox(height: AppSpacing.md),
            _actionsSection(context),
          ],
        );
      },
    );
  }

  final Set<String> _selectedTestIds = {};

  Future<Map<String, dynamic>> _loadTestsAndSummary(String id) async {
    try {
      final testsData = await ref
          .read(apiClientProvider)
          .get('/api/v1/ideas/$id/tests');
      final summaryData = await ref
          .read(apiClientProvider)
          .get('/api/v1/ideas/$id/tests/summary');
      return {
        'tests':
            (testsData is Map ? testsData['tests'] : null) as List? ?? const [],
        'summary':
            (summaryData is Map
                    ? summaryData['data'] ?? summaryData
                    : summaryData)
                as Map<String, dynamic>? ??
            const {},
      };
    } catch (_) {
      return const {'tests': [], 'summary': {}};
    }
  }

  Future<void> _runIdeaTests(String id, List<String> testIds) async {
    try {
      setState(() => _testsRunning = true);
      await ref
          .read(apiClientProvider)
          .post('/api/v1/ideas/$id/tests/run', body: {'test_ids': testIds});
      // Poll for completion
      for (var i = 0; i < 30; i++) {
        await Future.delayed(const Duration(seconds: 2));
        if (!mounted) break;
        final status = await ref
            .read(apiClientProvider)
            .get('/api/v1/ideas/$id/tests/run-status');
        final run =
            (status is Map ? status['run'] : null) as Map<String, dynamic>?;
        if (run != null) {
          final statusStr = run['status']?.toString() ?? '';
          final progress = (run['progress'] as num?)?.toInt() ?? 0;
          if (mounted) setState(() => _testRunProgress = progress);
          if (statusStr == 'completed' || statusStr == 'failed') break;
        }
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    } finally {
      if (mounted) {
        setState(() {
          _testsRunning = false;
          _testRunProgress = 0;
        });
        _loadDetail();
      }
    }
  }

  Future<void> _repairFailingTests(String id) async {
    try {
      setState(() => _testsRepairing = true);
      await ref.read(ideasRepositoryProvider).repairFailingTests(id);
      ref.invalidate(_detailProvider(id));
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Repair preview queued. Review it on the Build tab.'),
        ),
      );
      final detail = _detail;
      if (detail != null) {
        final buildIndex = _buildTabs(
          detail,
        ).indexWhere((tab) => tab.text == 'Build');
        if (buildIndex >= 0 && buildIndex < _tabs.length) {
          _tabs.animateTo(buildIndex);
        }
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    } finally {
      if (mounted) setState(() => _testsRepairing = false);
    }
  }

  Future<void> _diagnoseTests(String id) async {
    try {
      setState(() => _testsDiagnosing = true);
      final data = await ref
          .read(apiClientProvider)
          .post('/api/v1/ideas/$id/tests/diagnose');
      final diagnosis =
          (data is Map ? data['diagnosis'] ?? data['message'] : null)
              ?.toString();
      if (mounted) setState(() => _testsDiagnosis = diagnosis);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    } finally {
      if (mounted) setState(() => _testsDiagnosing = false);
    }
  }

  Future<void> _addTest(String id) async {
    final name = _newTestName.text.trim();
    if (name.isEmpty) return;
    try {
      await ref
          .read(apiClientProvider)
          .post(
            '/api/v1/ideas/$id/tests',
            body: {'name': name, 'test_type': _newTestType},
          );
      _newTestName.clear();
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _updateTestStatus(
    String ideaId,
    String testId,
    String status,
  ) async {
    try {
      await ref
          .read(apiClientProvider)
          .patch(
            '/api/v1/ideas/$ideaId/tests/$testId',
            body: {'status': status},
          );
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _deleteTest(String ideaId, String testId) async {
    try {
      await ref
          .read(apiClientProvider)
          .delete('/api/v1/ideas/$ideaId/tests/$testId');
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _rerunTest(String ideaId, String testId) async {
    try {
      await ref
          .read(apiClientProvider)
          .post(
            '/api/v1/ideas/$ideaId/tests/run',
            body: {
              'test_ids': [testId],
            },
          );
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  void _showTestDetails(Map<String, dynamic> test) {
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(test['name']?.toString() ?? ''),
        content: SizedBox(
          width: 600,
          child: SingleChildScrollView(
            child: SelectableText(
              test['last_run_output']?.toString() ?? 'No output',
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

  // ---------- Scale ----------

  Widget _scaleTab(BuildContext context, IdeaDetail detail, bool isAdmin) {
    final idea = detail.idea;
    return FutureBuilder<Map<String, dynamic>>(
      future: _loadScaleData(idea.id),
      builder: (ctx, snap) {
        final data = snap.data ?? const {};
        final children = (data['children'] as List? ?? const [])
            .whereType<Map<String, dynamic>>()
            .toList();
        final releases = (data['releases'] as List? ?? const [])
            .whereType<Map<String, dynamic>>()
            .toList();
        final unassigned = children
            .where((k) => k['release_id'] == null)
            .toList();
        return ListView(
          padding: const EdgeInsets.all(AppSpacing.md),
          children: [
            Text('Scale', style: Theme.of(context).textTheme.headlineSmall),
            const SizedBox(height: AppSpacing.md),
            Text('Release management and updates.'),
            const SizedBox(height: AppSpacing.md),
            if (isAdmin) ...[
              Wrap(
                spacing: AppSpacing.sm,
                children: [
                  FilledButton.tonal(
                    onPressed: () => _createChild(idea.id, 'enhancement'),
                    child: const Text('Suggest an improvement'),
                  ),
                  FilledButton.tonal(
                    onPressed: () => _createChild(idea.id, 'bugfix'),
                    child: const Text('Report a problem'),
                  ),
                  FilledButton.tonal(
                    onPressed: () => _createRelease(idea.id),
                    child: const Text('New release'),
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.md),
            ],
            if (children.isEmpty)
              const Text('No suggestions yet — be the first.'),
            // Unassigned children
            if (unassigned.isNotEmpty) ...[
              Text(
                'No release yet (${unassigned.length} unassigned)',
                style: Theme.of(context).textTheme.titleSmall,
              ),
              const SizedBox(height: AppSpacing.xs),
              for (final k in unassigned)
                _scaleChildCard(k, idea.id, isAdmin, releases),
              const SizedBox(height: AppSpacing.md),
            ],
            // Releases
            for (final r in releases) ...[
              if (r['id'] != null) ...[
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.sm),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Text(
                              r['name']?.toString() ?? '',
                              style: Theme.of(context).textTheme.titleSmall,
                            ),
                            const SizedBox(width: AppSpacing.sm),
                            Text(
                              '${r['status']} · ${r['child_count']} ideas',
                              style: Theme.of(context).textTheme.bodySmall,
                            ),
                            if (isAdmin && r['id'] != null) ...[
                              const Spacer(),
                              TextButton(
                                onPressed: _releasePipelineActive(r)
                                    ? null
                                    : () => _runReleasePipeline(
                                        idea.id,
                                        r['id'].toString(),
                                      ),
                                child: const Text('Run pipeline'),
                              ),
                              if (_releasePipelineActive(r))
                                TextButton(
                                  key: Key('release_pipeline_stop_${r['id']}'),
                                  onPressed: () =>
                                      _stopReleasePipeline(r['id'].toString()),
                                  child: const Text('Stop'),
                                ),
                              TextButton(
                                onPressed: () =>
                                    _completeRelease(r['id'].toString()),
                                child: const Text('Mark done'),
                              ),
                              TextButton(
                                onPressed: () =>
                                    _deleteRelease(r['id'].toString()),
                                child: const Text('Delete'),
                              ),
                            ],
                          ],
                        ),
                        _releasePipelineStatus(context, r),
                        if (r['notes'] != null) ...[
                          const SizedBox(height: AppSpacing.xs),
                          Text(
                            r['notes'].toString(),
                            style: const TextStyle(fontSize: 12),
                          ),
                        ],
                        const SizedBox(height: AppSpacing.xs),
                        Text(
                          'Builds into: ${r['build_target']?['name'] ?? 'no repo yet'}',
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                        // Children in this release
                        ...children
                            .where(
                              (k) =>
                                  k['release_id']?.toString() ==
                                  r['id']?.toString(),
                            )
                            .map(
                              (k) => Padding(
                                padding: const EdgeInsets.only(
                                  top: AppSpacing.xs,
                                ),
                                child: _scaleChildCard(
                                  k,
                                  idea.id,
                                  isAdmin,
                                  releases,
                                ),
                              ),
                            ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: AppSpacing.sm),
              ],
            ],
            const SizedBox(height: AppSpacing.md),
            _actionsSection(context),
          ],
        );
      },
    );
  }

  Map<String, dynamic> _releasePipeline(Map<String, dynamic> release) {
    final pipeline = release['pipeline'];
    if (pipeline is Map) return Map<String, dynamic>.from(pipeline);
    return const <String, dynamic>{};
  }

  bool _releasePipelineActive(Map<String, dynamic> release) {
    final status = _releasePipeline(release)['status']?.toString() ?? 'idle';
    return status == 'running' || status == 'stopping';
  }

  Widget _releasePipelineStatus(
    BuildContext context,
    Map<String, dynamic> release,
  ) {
    final pipeline = _releasePipeline(release);
    final status = pipeline['status']?.toString() ?? 'idle';
    if (status == 'idle') return const SizedBox.shrink();

    const phaseLabels = {
      'prd': 'Brief',
      'design': 'Design',
      'build': 'Build',
      'test': 'Test',
    };
    final phase = pipeline['phase']?.toString() ?? '';
    final phaseLabel =
        phaseLabels[phase] ?? (phase.isEmpty ? 'Starting' : phase);
    final active = status == 'running' || status == 'stopping';
    final label = switch (status) {
      'running' => 'Running',
      'stopping' => 'Stopping',
      'done' => 'Done',
      'failed' => 'Failed',
      _ => status.toUpperCase(),
    };
    final headline = active ? '$label · $phaseLabel' : label;
    final color = switch (status) {
      'running' || 'stopping' => Colors.blue.shade700,
      'done' => Colors.green.shade700,
      'failed' => Colors.red.shade700,
      _ => Colors.grey.shade700,
    };

    final counts = pipeline['counts'] is Map
        ? Map<String, dynamic>.from(pipeline['counts'] as Map)
        : const <String, dynamic>{};
    final total = (pipeline['total'] as num?)?.toInt() ?? 0;
    final done = (counts[phase] as num?)?.toInt() ?? 0;
    final showProgress =
        active && total > 0 && ['prd', 'design', 'build'].contains(phase);
    final error = pipeline['error']?.toString();

    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.xs),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                key: Key('release_pipeline_status_${release['id']}'),
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.10),
                  border: Border.all(color: color),
                  borderRadius: BorderRadius.circular(4),
                ),
                child: Text(
                  headline,
                  style: TextStyle(fontSize: 11, color: color),
                ),
              ),
              if (showProgress) ...[
                const SizedBox(width: AppSpacing.sm),
                Text(
                  '$done/$total ${phaseLabel}s',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
            ],
          ),
          if (status == 'failed' && error != null && error.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.xs),
              child: Text(
                error,
                style: TextStyle(fontSize: 11, color: Colors.red.shade700),
              ),
            ),
        ],
      ),
    );
  }

  Widget _scaleChildCard(
    Map<String, dynamic> k,
    String parentId,
    bool isAdmin,
    List<Map<String, dynamic>> releases,
  ) {
    return Card(
      margin: const EdgeInsets.only(bottom: AppSpacing.xs),
      child: ListTile(
        title: Text('${k['reference_code']}: ${k['prompt_title']}'),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${k['status']} · ${k['child_kind']} · 💬 ${k['comments_count'] ?? 0}',
            ),
            Wrap(
              spacing: AppSpacing.xs,
              children: [
                _buildPill(
                  'Brief',
                  (k['actions_run'] as List?)?.contains('PRD_DOC') ?? false,
                ),
                _buildPill(
                  'Design',
                  (k['actions_run'] as List?)?.contains('DESIGN_DOC') ?? false,
                ),
                _buildPill(
                  'Built',
                  (k['actions_run'] as List?)?.contains('BUILD_CODE') ?? false,
                ),
                if (k['build_status'] != null)
                  _buildPill('Build: ${k['build_status']['status']}', true),
              ],
            ),
          ],
        ),
        trailing: isAdmin
            ? DropdownButton<String>(
                hint: const Text('Move to...'),
                items: [
                  ...releases
                      .where((r) => r['id'] != null)
                      .map(
                        (r) => DropdownMenuItem(
                          value: r['id'].toString(),
                          child: Text(r['name']?.toString() ?? ''),
                        ),
                      ),
                ],
                onChanged: (v) {
                  if (v != null) _moveChildToRelease(k['id'].toString(), v);
                },
              )
            : null,
      ),
    );
  }

  Widget _buildPill(String label, bool done) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: done ? Colors.green.shade50 : Colors.grey.shade100,
        border: Border.all(
          color: done ? Colors.green.shade300 : Colors.grey.shade300,
        ),
        borderRadius: BorderRadius.circular(4),
      ),
      child: Text(
        label,
        style: TextStyle(
          fontSize: 10,
          color: done ? Colors.green.shade700 : Colors.grey.shade600,
        ),
      ),
    );
  }

  Future<Map<String, dynamic>> _loadScaleData(String id) async {
    try {
      final children = await ref
          .read(apiClientProvider)
          .get('/api/v1/ideas/$id/children');
      final releases = await ref
          .read(apiClientProvider)
          .get('/api/v1/ideas/$id/releases');
      return {
        'children':
            (children is Map ? children['ideas'] : null) as List? ?? const [],
        'releases':
            (releases is Map ? releases['releases'] : null) as List? ??
            const [],
        'build_targets':
            (releases is Map ? releases['build_targets'] : null) as List? ??
            const [],
      };
    } catch (_) {
      return const {'children': [], 'releases': [], 'build_targets': []};
    }
  }

  Future<void> _createRelease(String parentId) async {
    final nameCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('New release'),
        content: TextField(
          controller: nameCtrl,
          decoration: const InputDecoration(labelText: 'Name'),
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
    try {
      await ref
          .read(apiClientProvider)
          .post(
            '/api/v1/ideas/$parentId/releases',
            body: {'name': nameCtrl.text.trim()},
          );
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _moveChildToRelease(String childId, String releaseId) async {
    try {
      await ref
          .read(apiClientProvider)
          .patch(
            '/api/v1/releases/$releaseId/assign',
            body: {'idea_id': childId},
          );
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _completeRelease(String releaseId) async {
    try {
      await ref
          .read(apiClientProvider)
          .post('/api/v1/releases/$releaseId/complete');
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _deleteRelease(String releaseId) async {
    try {
      await ref.read(apiClientProvider).delete('/api/v1/releases/$releaseId');
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _runReleasePipeline(String parentId, String releaseId) async {
    try {
      await ref
          .read(apiClientProvider)
          .post('/api/v1/releases/$releaseId/pipeline');
      ref.invalidate(pipelineStatusProvider);
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _stopReleasePipeline(String releaseId) async {
    try {
      await ref
          .read(apiClientProvider)
          .post('/api/v1/releases/$releaseId/pipeline/stop');
      ref.invalidate(pipelineStatusProvider);
      if (mounted) _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _createChild(String parentId, String kind) async {
    final titleCtrl = TextEditingController();
    final bodyCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(
          kind == 'enhancement' ? 'Suggest an improvement' : 'Report a problem',
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: titleCtrl,
              decoration: const InputDecoration(labelText: 'Title'),
            ),
            TextField(
              controller: bodyCtrl,
              decoration: const InputDecoration(labelText: 'Description'),
              maxLines: 3,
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
    try {
      await ref
          .read(apiClientProvider)
          .post(
            '/api/v1/ideas',
            body: {
              'prompt_title': titleCtrl.text.trim(),
              'raw_content': bodyCtrl.text.trim().isEmpty
                  ? titleCtrl.text.trim()
                  : bodyCtrl.text.trim(),
              'parent_id': parentId,
              'child_kind': kind,
            },
          );
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Created.')));
        _loadDetail();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  // ---------- Build version tools ----------

  Future<void> _showBuildDiff(
    BuildContext context,
    String ideaId,
    int fromVersion,
    int toVersion,
  ) async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      final data = await ref
          .read(ideasRepositoryProvider)
          .buildVersionDiff(ideaId, fromVersion, toVersion);
      if (!context.mounted) return;
      final lines = <String>[
        'added: ${(data['added'] as List? ?? []).join(', ')}',
        'removed: ${(data['removed'] as List? ?? []).join(', ')}',
        'changed: ${(data['changed'] as List? ?? []).join(', ')}',
        '',
        for (final diff in (data['diffs'] as List? ?? const []))
          ...((diff as Map)['lines'] as List? ?? const []).map(
            (line) => line.toString(),
          ),
      ];
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Build v$fromVersion → v$toVersion'),
          content: SizedBox(
            width: 620,
            child: SingleChildScrollView(
              child: SelectableText(lines.join('\n')),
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
    } catch (e) {
      if (mounted) {
        messenger.showSnackBar(SnackBar(content: Text('Compare failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _promoteBuild(
    BuildContext context,
    String ideaId,
    int version,
  ) async {
    final messenger = ScaffoldMessenger.of(context);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Restore build?'),
        content: Text(
          'This writes build v$version back into its repo, removes files added by later versions, and re-runs verification.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Restore'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await ref
          .read(ideasRepositoryProvider)
          .promoteBuildVersion(ideaId, version);
      if (!mounted) return;
      setState(() => _selectedBuildVersion = null);
      await _loadDetail();
      if (mounted) {
        messenger.showSnackBar(
          const SnackBar(content: Text('Build restored; verification queued.')),
        );
      }
    } catch (e) {
      if (mounted) {
        messenger.showSnackBar(SnackBar(content: Text('Restore failed: ${friendlyError(e)}')));
      }
    }
  }

  // ---------- Generated documents ----------

  Widget _documentsSection(BuildContext context, String ideaId) {
    return FutureBuilder<List<Map<String, dynamic>>>(
      future: ref.read(ideasRepositoryProvider).documents(ideaId),
      builder: (ctx, snap) {
        final docs = snap.data ?? const [];
        if (snap.hasError) {
          return Text('Documents unavailable: ${snap.error}');
        }
        if (docs.isEmpty) return const SizedBox.shrink();
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Documents', style: Theme.of(ctx).textTheme.titleSmall),
            for (final doc in docs)
              ListTile(
                dense: true,
                key: ValueKey('doc_${doc['kind']}'),
                title: Text(doc['kind']?.toString() ?? ''),
                subtitle: Text('v${doc['version']}'),
                trailing: Wrap(
                  children: [
                    IconButton(
                      icon: const Icon(Icons.edit_outlined, size: 18),
                      tooltip: 'Edit',
                      onPressed: () => _editDocument(ctx, ideaId, doc),
                    ),
                    IconButton(
                      icon: const Icon(Icons.download_outlined, size: 18),
                      tooltip: 'Export Markdown',
                      onPressed: () => _exportDocument(ctx, ideaId, doc),
                    ),
                  ],
                ),
              ),
          ],
        );
      },
    );
  }

  Future<void> _editDocument(
    BuildContext context,
    String ideaId,
    Map<String, dynamic> doc,
  ) async {
    final kind = doc['kind'].toString();
    final repo = ref.read(ideasRepositoryProvider);
    final messenger = ScaffoldMessenger.of(context);
    final current = await repo.document(ideaId, kind);
    if (!context.mounted) return;
    final controller = TextEditingController(
      text: (current['content'] as Map?)?['markdown']?.toString() ?? '',
    );
    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Edit $kind'),
        content: SizedBox(
          width: 600,
          height: 400,
          child: TextField(
            controller: controller,
            maxLines: null,
            expands: true,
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
    );
    if (saved != true) return;
    try {
      final version = await repo.saveDocument(ideaId, kind, controller.text);
      if (mounted) {
        messenger.showSnackBar(SnackBar(content: Text('Saved v$version')));
      }
      setState(() {});
    } catch (e) {
      if (mounted) {
        messenger.showSnackBar(SnackBar(content: Text('Save failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _exportDocument(
    BuildContext context,
    String ideaId,
    Map<String, dynamic> doc,
  ) async {
    final kind = doc['kind'].toString();
    final messenger = ScaffoldMessenger.of(context);
    try {
      final markdown = await ref
          .read(ideasRepositoryProvider)
          .exportDocument(ideaId, kind);
      if (!context.mounted) return;
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('$kind (Markdown)'),
          content: SizedBox(
            width: 600,
            child: SingleChildScrollView(child: SelectableText(markdown)),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Close'),
            ),
          ],
        ),
      );
    } catch (e) {
      if (mounted) {
        messenger.showSnackBar(SnackBar(content: Text('Export failed: ${friendlyError(e)}')));
      }
    }
  }

  // ---------- Build verification ----------

  Future<void> _applyBuildFix(
    BuildContext context,
    String ideaId,
    List<String> lines,
  ) async {
    final messenger = ScaffoldMessenger.of(context);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Apply compatible requirements?'),
        content: SingleChildScrollView(
          child: Text(
            'This writes the following lines to the generated requirements.txt '
            'files, then re-runs verification:\n\n${lines.join('\n')}',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Apply'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await ref.read(ideasRepositoryProvider).applyBuildFix(ideaId);
      if (mounted) {
        messenger.showSnackBar(
          const SnackBar(content: Text('Fix applied; verification queued.')),
        );
        setState(() {});
      }
    } catch (e) {
      if (mounted) {
        messenger.showSnackBar(SnackBar(content: Text('Fix failed: ${friendlyError(e)}')));
      }
    }
  }

  Widget _auditFindingsCard(
    Map<String, dynamic> findings, {
    required bool blocked,
  }) {
    final verdict = findings['verdict']?.toString() ?? 'warn';
    final color = blocked || verdict == 'block'
        ? Colors.red.shade50
        : verdict == 'warn'
            ? Colors.orange.shade50
            : Colors.green.shade50;
    final items = <String>[
      for (final key in const ['regressions', 'hazards', 'test_gaps'])
        if (findings[key] is List)
          for (final entry in findings[key] as List) '$key: $entry',
    ];
    return Container(
      key: const Key('build_audit_findings'),
      margin: const EdgeInsets.only(top: AppSpacing.sm, bottom: AppSpacing.sm),
      padding: const EdgeInsets.all(AppSpacing.sm),
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(6),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Diff audit: ${verdict.toUpperCase()}'
            '${findings['audited_model'] != null ? ' · ${findings['audited_model']}' : ''}',
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12),
          ),
          if (findings['summary'] != null &&
              findings['summary'].toString().isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                findings['summary'].toString(),
                style: const TextStyle(fontSize: 12),
              ),
            ),
          for (final item in items.take(12))
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text('• $item', style: const TextStyle(fontSize: 11)),
            ),
        ],
      ),
    );
  }

  Future<void> _rollbackBuild(
    BuildContext ctx,
    String ideaId,
    String tag,
  ) async {
    final messenger = ScaffoldMessenger.of(ctx);
    final ok = await showDialog<bool>(
      context: ctx,
      builder: (dialogCtx) => AlertDialog(
        title: const Text('Restore last verified build?'),
        content: Text(
          'This restores $tag and discards unverified edits made in the '
          'build repo since then. Ignored files such as .venv/ are kept. '
          'Continue?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogCtx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('confirm_build_rollback'),
            onPressed: () => Navigator.of(dialogCtx).pop(true),
            child: const Text('Restore'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    try {
      final data = await ref
          .read(ideasRepositoryProvider)
          .rollbackBuild(ideaId);
      if (ctx.mounted) {
        messenger.showSnackBar(
          SnackBar(content: Text(data['message']?.toString() ?? 'Restored.')),
        );
        setState(() {});
      }
    } catch (e) {
      if (ctx.mounted) {
        messenger.showSnackBar(SnackBar(content: Text('Rollback failed: ${friendlyError(e)}')));
      }
    }
  }

  Widget _verificationSection(BuildContext context, String ideaId) {
    return FutureBuilder<Map<String, dynamic>>(
      future: ref.read(ideasRepositoryProvider).buildVerification(ideaId),
      builder: (ctx, snap) {
        final data = snap.data ?? const <String, dynamic>{};
        final state = data['state']?.toString() ?? 'none';
        if (state == 'none') return const SizedBox.shrink();
        final icon = switch (state) {
          'healthy' => Icons.check_circle_outline,
          'failed' => Icons.error_outline,
          _ => Icons.schedule,
        };
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(icon, size: 16),
                const SizedBox(width: AppSpacing.xs),
                Text(
                  'Verification: $state',
                  style: Theme.of(context).textTheme.titleSmall,
                ),
                const Spacer(),
                TextButton(
                  key: const Key('refresh_verification'),
                  onPressed: () => setState(() {}),
                  child: const Text('Refresh'),
                ),
              ],
            ),
            if (data['cause'] != null)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.xs),
                child: Text(
                  'What happened: ${data['cause']}',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ),
            if (data['next_steps'] is List &&
                (data['next_steps'] as List).isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.xs),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'What to do next:',
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                    for (final step in data['next_steps'] as List)
                      Padding(
                        padding: const EdgeInsets.only(left: 12),
                        child: Text(
                          '• $step',
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                      ),
                  ],
                ),
              ),
            if (state == 'failed')
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.xs),
                child: Wrap(
                  spacing: AppSpacing.sm,
                  children: [
                    if (data['suggested_requirements'] is List &&
                        (data['suggested_requirements'] as List).isNotEmpty)
                      TextButton.icon(
                        key: const Key('apply_build_fix'),
                        icon: const Icon(Icons.build_outlined, size: 16),
                        label: const Text('Apply compatible requirements'),
                        onPressed: () => _applyBuildFix(
                          ctx,
                          ideaId,
                          List<String>.from(
                            data['suggested_requirements'] as List,
                          ),
                        ),
                      ),
                    TextButton.icon(
                      key: const Key('copy_build_fix'),
                      icon: const Icon(Icons.copy, size: 16),
                      label: const Text('Copy fix'),
                      onPressed: () {
                        final lines = data['suggested_requirements'] is List
                            ? List<String>.from(
                                data['suggested_requirements'] as List,
                              )
                            : <String>[];
                        if (lines.isNotEmpty) {
                          Clipboard.setData(
                            ClipboardData(text: lines.join('\n')),
                          );
                        }
                      },
                    ),
                    TextButton.icon(
                      key: const Key('reverify_build'),
                      icon: const Icon(Icons.refresh, size: 16),
                      label: const Text('Re-verify'),
                      onPressed: () async {
                        await ref
                            .read(ideasRepositoryProvider)
                            .reverifyBuild(ideaId);
                        if (ctx.mounted) setState(() {});
                      },
                    ),
                    if (data['last_verified'] != null)
                      TextButton.icon(
                        key: const Key('rollback_build'),
                        icon: const Icon(Icons.restore, size: 16),
                        label: Text('Restore ${data['last_verified']}'),
                        onPressed: () => _rollbackBuild(
                          ctx,
                          ideaId,
                          data['last_verified'].toString(),
                        ),
                      ),
                  ],
                ),
              ),
            if (data['log_tail'] != null &&
                data['log_tail'].toString().isNotEmpty)
              ExpansionTile(
                key: const Key('verification_log'),
                title: const Text('Log tail', style: TextStyle(fontSize: 12)),
                children: [
                  Container(
                    padding: const EdgeInsets.all(AppSpacing.sm),
                    color: Theme.of(
                      context,
                    ).colorScheme.surfaceContainerHighest,
                    child: SelectableText(
                      data['log_tail'].toString(),
                      style: const TextStyle(
                        fontFamily: 'monospace',
                        fontSize: 11,
                      ),
                    ),
                  ),
                ],
              ),
          ],
        );
      },
    );
  }

  // ---------- Managed app section (Build) ----------

  Widget _managedAppSection(BuildContext context, IdeaDetail detail) {
    final idea = detail.idea;
    final instanceId = idea.instanceId;
    if (instanceId == null) return const SizedBox.shrink();
    return FutureBuilder<Map<String, dynamic>?>(
      future: _loadManagedApp(instanceId, idea.id),
      builder: (ctx, snap) {
        final app = snap.data;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'One-click run',
              style: Theme.of(context).textTheme.titleSmall,
            ),
            const SizedBox(height: AppSpacing.xs),
            if (app == null)
              FilledButton.tonal(
                onPressed: () => _configureManagedApp(instanceId, idea.id),
                child: const Text('Enable one-click run'),
              )
            else ...[
              Text('Status: ${app['live']?['state'] ?? app['state']}'),
              if (app['health_url'] != null)
                Text('Health: ${app['health_url']}'),
              const SizedBox(height: AppSpacing.xs),
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.xs,
                children: [
                  if ((app['live']?['state'] ?? app['state']) != 'running')
                    FilledButton(
                      onPressed: () =>
                          _startManagedApp(instanceId, app['id'].toString()),
                      child: const Text('Start'),
                    )
                  else
                    FilledButton(
                      style: FilledButton.styleFrom(
                        backgroundColor: Colors.red,
                      ),
                      onPressed: () =>
                          _stopManagedApp(instanceId, app['id'].toString()),
                      child: const Text('Stop'),
                    ),
                  if (app['open_url'] != null)
                    OutlinedButton(
                      key: const Key('open_app_button'),
                      onPressed: () => _openAppUrl(app['open_url'].toString()),
                      child: const Text('Open app'),
                    ),
                  OutlinedButton(
                    onPressed: () => _configureManagedApp(instanceId, idea.id),
                    child: const Text('Update setup'),
                  ),
                  OutlinedButton(
                    onPressed: () =>
                        _loadLogs(instanceId, app['id'].toString()),
                    child: const Text('Refresh logs'),
                  ),
                  OutlinedButton(
                    // BUG.114: fetch first if logs were never loaded —
                    // copying an empty string silently did nothing.
                    onPressed: () =>
                        _copyAppLogs(instanceId, app['id'].toString()),
                    child: const Text('Copy logs'),
                  ),
                  OutlinedButton(
                    onPressed: () =>
                        _clearLogs(instanceId, app['id'].toString()),
                    child: const Text('Clear logs'),
                  ),
                  OutlinedButton(
                    onPressed: _diagnosingApp
                        ? null
                        : () => _diagnoseApp(instanceId, app['id'].toString()),
                    child: Text(
                      _diagnosingApp ? 'Diagnosing…' : 'Diagnose failures',
                    ),
                  ),
                ],
              ),
              if (_appLogs != null) ...[
                const SizedBox(height: AppSpacing.xs),
                Container(
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  decoration: BoxDecoration(
                    color: Colors.black87,
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: SelectableText(
                    _appLogs!,
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 10,
                      color: Colors.greenAccent,
                    ),
                  ),
                ),
              ],
            ],
          ],
        );
      },
    );
  }

  Future<void> _loadLogs(String instanceId, String appId) async {
    try {
      final data = await ref
          .read(apiClientProvider)
          .get('/api/v1/instances/$instanceId/managed-apps/$appId/logs');
      if (mounted) setState(() => _appLogs = logsFromPayload(data));
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  /// BUG.114: load logs first when they were never refreshed, then
  /// copy; empty logs get feedback instead of a silent no-op.
  Future<void> _copyAppLogs(String instanceId, String appId) async {
    if ((_appLogs ?? '').trim().isEmpty) {
      await _loadLogs(instanceId, appId);
    }
    if (!mounted) return;
    final logs = _appLogs ?? '';
    if (logs.trim().isEmpty) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('No logs yet')));
      return;
    }
    await _copyText(context, logs, 'Logs');
  }

  Future<void> _clearLogs(String instanceId, String appId) async {
    try {
      final data = await ref
          .read(apiClientProvider)
          .post('/api/v1/instances/$instanceId/managed-apps/$appId/logs/clear');
      final cleared = data is Map ? data['cleared'] == true : false;
      if (mounted) {
        setState(
          () => _appLogs = cleared ? 'No output yet.' : 'No log file to clear.',
        );
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(cleared ? 'Logs cleared' : 'No log file to clear'),
          ),
        );
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }
  }

  Future<void> _diagnoseApp(String instanceId, String appId) async {
    // BUG.112: diagnosis can now wait up to ~2 min for a cold local
    // model — show working state instead of looking dead.
    if (_diagnosingApp) return;
    setState(() => _diagnosingApp = true);
    try {
      final data = await ref
          .read(apiClientProvider)
          .post('/api/v1/instances/$instanceId/managed-apps/$appId/diagnose');
      final diagnosis =
          (data is Map ? data['diagnosis'] : null)?.toString() ??
          'No diagnosis returned.';
      if (!mounted) return;
      showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Startup diagnosis'),
          content: SizedBox(width: 500, child: SelectableText(diagnosis)),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Close'),
            ),
          ],
        ),
      );
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    } finally {
      if (mounted) setState(() => _diagnosingApp = false);
    }
  }

  /// BUG.192: wait for the confirm-write task to finish before claiming
  /// success; the HTTP 202 only means the task was queued.
  Future<Map<String, dynamic>?> _pollActionRun(
    String ideaId,
    String? runId,
  ) async {
    if (runId == null || runId.isEmpty) return null;
    final client = ref.read(apiClientProvider);
    final deadline = DateTime.now().add(const Duration(minutes: 50));
    while (mounted && DateTime.now().isBefore(deadline)) {
      final data = await client.get(
        '/api/v1/ideas/$ideaId/actions/$runId/status',
      );
      final map = data is Map ? Map<String, dynamic>.from(data) : null;
      final status = (map?['status'] ?? '').toString().toUpperCase();
      if (status == 'SUCCESS' || status == 'FAILED') return map;
      await Future<void>.delayed(const Duration(seconds: 3));
    }
    return null;
  }

  Future<void> _writeBuildFiles(String ideaId, ActionResult result) async {
    final targetId =
        result.targetId ?? result.output?['target_id']?.toString();
    if (targetId == null) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('No build target found.')));
      }
      return;
    }
    if (mounted) setState(() => _writingBuild = true);
    try {
      final accepted = await ref.read(apiClientProvider).post(
            '/api/v1/ideas/$ideaId/actions',
            body: {
              'action_type': 'BUILD_CODE',
              'target_id': targetId,
              'confirm_build': true,
            },
          );
      final runId = (accepted is Map ? accepted['run_id'] : null)?.toString();
      final status = await _pollActionRun(ideaId, runId);
      final state = (status?['status'] ?? '').toString().toUpperCase();
      if (state == 'FAILED' || (status != null && state != 'SUCCESS')) {
        final reason = status == null
            ? 'Writing files is still running. Keep this page open; it updates automatically.'
            : friendlyError(
                status['error']?.toString() ??
                    'Writing files did not finish. Try again.',
              );
        if (mounted) {
          ScaffoldMessenger.of(
            context,
          ).showSnackBar(SnackBar(content: Text(reason)));
        }
        await _loadDetail();
        return;
      }
      final instanceId = _detail?.idea.instanceId;
      if (instanceId != null) {
        try {
          await ref
              .read(apiClientProvider)
              .post(
                '/api/v1/instances/$instanceId/managed-apps',
                body: {'idea_id': ideaId, 'target_id': targetId},
              );
        } catch (_) {}
      }
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Build written.')));
        await _loadDetail();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    } finally {
      if (mounted && _writingBuild) setState(() => _writingBuild = false);
    }
  }

  Future<Map<String, dynamic>?> _loadManagedApp(
    String instanceId,
    String ideaId,
  ) async {
    try {
      final data = await ref
          .read(apiClientProvider)
          .get('/api/v1/instances/$instanceId/managed-apps');
      final apps = (data is Map ? data['apps'] : null) as List? ?? const [];
      for (final a in apps) {
        if (a is Map && a['idea_id']?.toString() == ideaId) {
          return a.cast<String, dynamic>();
        }
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  /// Cached state for the guided checklist (REQ.155). Created on detail load
  /// rather than in FutureBuilder.build so 5 s polls never blank the card.
  Future<Map<String, dynamic>?> _loadChecklistState(IdeaDetail detail) async {
    final instanceId = detail.idea.instanceId;
    Map<String, dynamic>? verification;
    try {
      verification = await ref
          .read(ideasRepositoryProvider)
          .buildVerification(detail.idea.id);
    } catch (_) {}
    final app = instanceId == null
        ? null
        : await _loadManagedApp(instanceId, detail.idea.id);
    return {
      'verification': verification,
      'app': app,
    };
  }

  void _switchToTab(IdeaDetail detail, String prefix) {
    final index = _buildTabs(detail)
        .indexWhere((t) => (t.text ?? '').startsWith(prefix));
    if (index >= 0) _tabs.animateTo(index);
  }

  /// REQ.155: launch the generated app in a browser tab with a plain
  /// copy-and-paste fallback if the browser blocks the popup.
  Future<void> _openAppUrl(String url) async {
    bool opened = false;
    try {
      opened = await openExternalUrl(url);
    } catch (_) {}
    if (!mounted) return;
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Open your app'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              opened
                  ? 'Your app should open in a new browser tab. If it did not, copy this link and paste it into a new tab:'
                  : 'Copy this link and paste it into a new browser tab to open your app:',
            ),
            const SizedBox(height: AppSpacing.sm),
            SelectableText(url),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => _copyText(ctx, url, 'App URL'),
            child: const Text('Copy link'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Done'),
          ),
        ],
      ),
    );
  }

  Future<Map<String, dynamic>?> _loadSetupStatus() async {
    try {
      final data = await ref
          .read(apiClientProvider)
          .get('/api/v1/setup/status');
      return data is Map ? Map<String, dynamic>.from(data) : null;
    } catch (_) {
      return null;
    }
  }

  Future<void> _retrySetup() async {
    try {
      await ref.read(apiClientProvider).post('/api/v1/setup/retry');
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Setup check started.')),
        );
        setState(() => _setupStatusFuture = _loadSetupStatus());
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed: ${friendlyError(e)}')),
        );
      }
    }
  }

  /// REQ.158: surface first-run prerequisites in plain language instead of
  /// telling non-technical users to run shell commands or visit a missing
  /// "Admin → AI Settings" screen.
  Widget _gettingStartedCard() {
    return FutureBuilder<Map<String, dynamic>?>(
      future: _setupStatusFuture,
      builder: (ctx, snap) {
        final data = snap.data;
        if (data == null || data['ready'] == true) {
          return const SizedBox.shrink();
        }
        final msg = (data['message'] ?? 'Setting up your AI models…').toString();
        final busy = data['bootstrap'] is Map &&
            (data['bootstrap'] as Map)['state'] == 'running';
        return Card(
          key: const Key('getting_started_card'),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.sm),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Getting started',
                    style: Theme.of(ctx).textTheme.titleSmall),
                const SizedBox(height: AppSpacing.xs),
                Text(msg),
                if (busy) ...[
                  const SizedBox(height: AppSpacing.xs),
                  const LinearProgressIndicator(),
                ],
                const SizedBox(height: AppSpacing.xs),
                TextButton(
                  onPressed: _retrySetup,
                  child: const Text('Retry setup'),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  /// REQ.155: one plain-language path from an Idea to a running app.
  Widget _createAppChecklist(IdeaDetail detail) {
    final hasBrief = detail.actions.any((a) => a.actionType == 'PRD_DOC');
    final hasDesign = detail.actions.any((a) => a.actionType == 'DESIGN_DOC');
    final build = detail.actions
        .where((a) => a.actionType == 'BUILD_CODE' && a.isCurrent)
        .firstOrNull;
    final hasPreview = build != null;
    final isWritten = build?.output?['written'] == true;
    return FutureBuilder<Map<String, dynamic>?>(
      future: _checklistStateFuture,
      builder: (ctx, snapshot) {
        final verification = (snapshot.data?['verification'] as Map?) ?? const {};
        final app = snapshot.data?['app'] as Map<String, dynamic>?;
        final verified = verification['healthy'] == true ||
            verification['status'] == 'healthy' ||
            verification['ok'] == true;
        final appState = (app?['live']?['state'] ?? app?['state'] ?? '')
            .toString();
        final openUrl = app?['open_url']?.toString();
        // REQ.155: only reveal steps unlocked by the current lifecycle stage
        // so a non-technical user is never offered an action the server gates.
        final status = detail.idea.status.toUpperCase();
        final canDesign = {'MAP', 'SHIP', 'SCALE', 'FREEZE'}.contains(status);
        final canBuild = {'SHIP', 'SCALE', 'FREEZE'}.contains(status);
        final steps = <({String label, bool done, String? action, VoidCallback? onTap})>[
          (
            label: '1. Write a Brief',
            done: hasBrief,
            action: hasBrief ? null : 'Run Brief',
            onTap: () => _regenerateAction('PRD_DOC', 'Brief'),
          ),
          if (hasBrief && canDesign) ...[
            (
              label: '2. Create a Design',
              done: hasDesign,
              action: hasDesign ? null : 'Run Design',
              onTap: () => _regenerateAction('DESIGN_DOC', 'Design'),
            ),
          ],
          if (hasDesign && canBuild) ...[
            (
              label: '3. Generate a Build preview',
              done: hasPreview,
              action: hasPreview ? null : 'Run Build',
              onTap: () => _regenerateAction('BUILD_CODE', 'Build'),
            ),
            (
              label: '4. Write the app files',
              done: isWritten,
              action: isWritten || !hasPreview ? null : 'Review & write',
              onTap: () => _switchToTab(detail, 'Build'),
            ),
            (
              label: '5. Check that the app starts',
              done: verified,
              action: !isWritten ? null : (verified ? null : 'Verify'),
              onTap: () => _switchToTab(detail, 'Build'),
            ),
            (
              label: '6. Start the app',
              done: appState == 'running',
              action: !verified || app == null
                  ? null
                  : (appState == 'running' ? null : 'Start'),
              onTap: app != null && detail.idea.instanceId != null
                  ? () => _startManagedApp(
                      detail.idea.instanceId!,
                      app['id'].toString(),
                    )
                  : null,
            ),
            (
              label: '7. Open your app',
              done: false,
              action: openUrl != null && appState == 'running' ? 'Open app' : null,
              onTap: openUrl != null ? () => _openAppUrl(openUrl) : null,
            ),
          ],
        ];
        return Card(
          key: const Key('create_app_checklist'),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.sm),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Create your app',
                  style: Theme.of(ctx).textTheme.titleMedium,
                ),
                const SizedBox(height: AppSpacing.xs),
                const Text(
                  'Follow these steps in order. Each step explains what happened if it needs attention.',
                  style: TextStyle(fontSize: 12),
                ),
                const SizedBox(height: AppSpacing.sm),
                for (final step in steps)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 2),
                    child: Row(
                      children: [
                        Icon(
                          step.done
                              ? Icons.check_circle
                              : Icons.radio_button_unchecked,
                          size: 18,
                          color: step.done ? Colors.green : Colors.grey,
                        ),
                        const SizedBox(width: AppSpacing.sm),
                        Expanded(child: Text(step.label)),
                        if (step.action != null && step.onTap != null)
                          TextButton(
                            onPressed: step.onTap,
                            child: Text(step.action!),
                          ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        );
      },
    );
  }

  Future<void> _configureManagedApp(String instanceId, String ideaId) async {
    // Upsert using the latest written build's target.
    final detail = _detail;
    final buildResults =
        detail?.actions.where((a) => a.actionType == 'BUILD_CODE').toList() ??
        const [];
    final targetId = buildResults.isNotEmpty
        ? buildResults.first.targetId
        : null;
    if (targetId == null) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Confirm a build first.')));
      }
      return;
    }
    try {
      await ref
          .read(apiClientProvider)
          .post(
            '/api/v1/instances/$instanceId/managed-apps',
            body: {'idea_id': ideaId, 'target_id': targetId},
          );
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Configured.')));
        _loadDetail();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _startManagedApp(String instanceId, String appId) async {
    try {
      await ref
          .read(apiClientProvider)
          .post('/api/v1/instances/$instanceId/managed-apps/$appId/start');
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Started.')));
        _loadDetail();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _stopManagedApp(String instanceId, String appId) async {
    try {
      await ref
          .read(apiClientProvider)
          .post('/api/v1/instances/$instanceId/managed-apps/$appId/stop');
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Stopped.')));
        _loadDetail();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  // _loadLogs replaced by the _appLogs-setting version above.

  // ---------- Analysis ----------

  Widget _analysisTab(BuildContext context, IdeaDetail detail) {
    const lifecycle = {
      'PRD_DOC',
      'DESIGN_DOC',
      'BUILD_CODE',
      'BUILD_REVIEW',
      'REFINE',
      'FULL_PIPELINE',
    };
    final analysisActions = detail.actions
        .where((a) => !lifecycle.contains(a.actionType))
        .toList();
    if (analysisActions.isEmpty) {
      return const Center(child: Text('No analyses yet.'));
    }
    final groupedActions = groupAnalysisActions<ActionResult>(
      analysisActions,
      keyOf: (a) => a.actionType,
      groupOf: (_) => null,
    );
    final orderedGroups = orderedAnalysisGroups(groupedActions.keys);
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        _ideaUsageCard(context, detail),
        for (final group in orderedGroups) ...[
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.md),
            child: Text(group, style: Theme.of(context).textTheme.titleMedium),
          ),
          ...[
            for (final action
                in groupedActions[group] ?? const <ActionResult>[])
              Card(
                child: ListTile(
                  title: Text(
                    analysisTitle(
                      action,
                      _actionLabelMap[action.actionType] ?? action.actionType,
                    ),
                  ),
                  subtitle: Text(
                    _analysisSummary(action.output),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  onTap: () => _showAnalysis(context, action),
                ),
              ),
          ],
        ],
      ],
    );
  }

  // ---------- AI usage (per idea, per provider/model) ----------

  Future<Map<String, dynamic>> _ideaUsageFuture(
    BuildContext context,
    IdeaDetail detail,
  ) async {
    final instanceId = detail.idea.instanceId;
    if (instanceId == null) {
      return const {};
    }
    try {
      final data = await ref
          .read(apiClientProvider)
          .get('/api/v1/instances/$instanceId/ideas/${detail.idea.id}/usage');
      if (data is Map<String, dynamic>) {
        return data;
      }
      return const {};
    } catch (_) {
      return const {};
    }
  }

  Widget _ideaUsageCard(BuildContext context, IdeaDetail detail) {
    final instanceId = detail.idea.instanceId;
    if (instanceId == null) {
      return const SizedBox.shrink();
    }
    return FutureBuilder<Map<String, dynamic>>(
      future: _ideaUsageFuture(context, detail),
      builder: (context, snapshot) {
        final data = snapshot.data;
        if (data == null || data.isEmpty) {
          return const SizedBox.shrink();
        }
        final costCents = (data['cost_cents'] as num?)?.toInt() ?? 0;
        final byModel = (data['by_model'] as List? ?? const [])
            .whereType<Map>()
            .toList();
        if (byModel.isEmpty) {
          return const SizedBox.shrink();
        }
        return Card(
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'AI usage',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: AppSpacing.sm),
                Text('Cost: \$${(costCents / 100).toStringAsFixed(2)}'),
                for (final m in byModel)
                  Text(
                    '${m['provider']} · ${m['model']}: \$${(m['cost_cents'] / 100).toStringAsFixed(2)} · ${m['prompt_tokens']} prompt + ${m['completion_tokens']} completion tokens',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
              ],
            ),
          ),
        );
      },
    );
  }

  // ---------- Chat ----------

  Widget _chatTab(BuildContext context, IdeaDetail detail) {
    final sessions = ref.watch(_chatSessionsProvider(widget.ideaId));
    return sessions.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => Center(child: Text('Chat failed: ${friendlyError(e)}')),
      data: (list) => ListView(
        padding: const EdgeInsets.all(AppSpacing.md),
        children: [
          Text('Chat', style: Theme.of(context).textTheme.headlineSmall),
          const SizedBox(height: AppSpacing.md),
          if (list.isEmpty) const Text('No chat sessions yet.'),
          for (final s in list)
            ListTile(
              title: Text(
                'Session ${s.id.substring(0, 8)} (${s.turns.length} turns)',
              ),
            ),
          const SizedBox(height: AppSpacing.md),
          TextField(
            controller: _chatDraft,
            decoration: const InputDecoration(hintText: 'Message...'),
          ),
          if (_streamingChatText.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.sm),
              child: SelectableText(
                key: const Key('chat_streaming_reply'),
                _streamingChatText,
              ),
            ),
          const SizedBox(height: AppSpacing.sm),
          FilledButton(
            onPressed: _sendingChat ? null : _sendChat,
            child: const Text('Send'),
          ),
        ],
      ),
    );
  }

  // ---------- Similar ideas ----------

  Widget _similarIdeasSection(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Text(
              'Similar ideas',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const Spacer(),
            if (_similarLoading)
              const SizedBox(
                width: 16,
                height: 16,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            else if (_similarError != null || _similarEmbeddingPending)
              TextButton.icon(
                key: const Key('retry_embedding'),
                icon: const Icon(Icons.refresh, size: 16),
                label: const Text('Retry embedding'),
                onPressed: () => _retryEmbedding(widget.ideaId),
              ),
          ],
        ),
        if (_similarEmbeddingPending)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              'This idea is not indexed yet. Similar ideas will appear once '
              'its embedding is ready — retry to generate it now.',
              key: const Key('similar_embedding_pending'),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          )
        else if (_similarError != null)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              similarIdeasMessage(_similarError!),
              key: const Key('similar_unavailable'),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          )
        else if (_similar.isEmpty && !_similarLoading)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              'No close matches found.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          )
        else
          for (final row in _similar)
            ListTile(
              dense: true,
              key: ValueKey(
                'similar_${row['id'] ?? row['idea_id'] ?? row['reference_code']}',
              ),
              title: Text(
                similarIdeaHeading(row),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
              subtitle: Text(
                similarIdeaSubtitle(row),
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
              ),
              onTap: () => Navigator.of(context).pushNamed(
                '/ideas/detail',
                arguments: (row['id'] ?? row['idea_id'])?.toString() ?? '',
              ),
            ),
      ],
    );
  }

  // ---------- Guided refine ----------

  Widget _guidedRefineSection(BuildContext context) {
    final snapshot = _refineSnapshot;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Guided refine', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: AppSpacing.xs),
        Text(
          'Answer one question at a time. Stop when you are ready to '
          'create the refined snapshot.',
          style: Theme.of(context).textTheme.bodySmall,
        ),
        const SizedBox(height: AppSpacing.sm),
        if (!_guidedRefineStarted && snapshot == null)
          FilledButton.icon(
            key: const Key('guided_refine_start'),
            onPressed: _guidedRefineBusy
                ? null
                : () => _callGuidedRefine(start: true),
            icon: const Icon(Icons.chat_bubble_outline, size: 16),
            label: const Text('Start guided refine'),
          )
        else ...[
          for (var i = 0; i < _refineMessages.length; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.xs),
              child: Align(
                alignment: _refineMessages[i]['role'] == 'user'
                    ? Alignment.centerRight
                    : Alignment.centerLeft,
                child: Text(
                  '${_refineMessages[i]['role'] == 'user' ? 'You' : 'Refine'}: '
                  '${_refineMessages[i]['content'] ?? ''}',
                  key: Key('guided_refine_${_refineMessages[i]['role']}_$i'),
                ),
              ),
            ),
          if (snapshot != null)
            Card(
              key: const Key('guided_refine_snapshot'),
              child: Padding(
                padding: const EdgeInsets.all(AppSpacing.md),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Refined snapshot',
                      style: Theme.of(context).textTheme.titleSmall,
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    for (final field in refineSnapshotFields)
                      if ((snapshot[field.$2] as String?)?.trim().isNotEmpty ??
                          false)
                        Padding(
                          padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                          child: Text('${field.$1}: ${snapshot[field.$2]}'),
                        ),
                    const SizedBox(height: AppSpacing.sm),
                    // REQ.132: apply the snapshot to the idea's fields.
                    Builder(
                      builder: (context) {
                        final user = ref.watch(currentUserProvider);
                        final canApply =
                            currentUserIsAdmin(user) ||
                            (user?['id']?.toString() ==
                                _detail?.idea.createdById);
                        final diff = refineSnapshotDiff(
                          _detail?.idea.structuredContent ?? const {},
                          snapshot,
                        );
                        if (!canApply) return const SizedBox.shrink();
                        if (diff.isEmpty) {
                          return const Row(
                            children: [
                              Icon(Icons.check_circle_outline, size: 16),
                              SizedBox(width: AppSpacing.xs),
                              Text('Applied to this idea'),
                            ],
                          );
                        }
                        return FilledButton.icon(
                          key: const Key('guided_refine_apply'),
                          onPressed: _refineApplying
                              ? null
                              : _applyRefineSnapshot,
                          icon: const Icon(Icons.upload_outlined, size: 16),
                          label: Text(
                            _refineApplying ? 'Applying…' : 'Apply to idea',
                          ),
                        );
                      },
                    ),
                  ],
                ),
              ),
            )
          else ...[
            Row(
              children: [
                Expanded(
                  child: TextField(
                    key: const Key('guided_refine_draft'),
                    controller: _refineDraft,
                    enabled: !_guidedRefineBusy,
                    decoration: const InputDecoration(
                      hintText: 'Your answer...',
                    ),
                    onSubmitted: (_) => _sendGuidedRefineAnswer(),
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                IconButton(
                  key: const Key('guided_refine_send'),
                  onPressed: _guidedRefineBusy ? null : _sendGuidedRefineAnswer,
                  icon: const Icon(Icons.send),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            TextButton.icon(
              key: const Key('guided_refine_stop'),
              onPressed: _guidedRefineBusy
                  ? null
                  : () => _callGuidedRefine(finalize: true),
              icon: const Icon(Icons.stop_circle_outlined, size: 16),
              label: const Text('Stop and create snapshot'),
            ),
          ],
        ],
        if (_guidedRefineBusy)
          const Padding(
            padding: EdgeInsets.only(top: AppSpacing.sm),
            child: SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
          ),
        if (_guidedRefineError != null)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.sm),
            child: Text(
              'Guided refine unavailable: $_guidedRefineError',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
      ],
    );
  }

  // ---------- Actions section ----------

  Widget _actionsSection(BuildContext context) {
    final available = ref.watch(_actionsProvider(widget.ideaId));
    return available.when(
      loading: () => const Padding(
        padding: EdgeInsets.symmetric(vertical: AppSpacing.sm),
        child: LinearProgressIndicator(),
      ),
      error: (e, _) => Align(
        alignment: Alignment.centerLeft,
        child: Text('Actions unavailable: ${friendlyError(e)}'),
      ),
      data: (payload) {
        final actions = (payload['actions'] as List? ?? const [])
            .whereType<Map<String, dynamic>>()
            .toList();
        if (actions.isEmpty) {
          return const Align(
            alignment: Alignment.centerLeft,
            child: Text('No actions available at this stage.'),
          );
        }
        final lifecycleKeys = {
          'PRD_DOC',
          'DESIGN_DOC',
          'BUILD_CODE',
          'BUILD_REVIEW',
        };
        final lifecycleActions = actions
            .where((a) => lifecycleKeys.contains(a['key']))
            .toList();
        final analysisActions = actions
            .where((a) => !lifecycleKeys.contains(a['key']))
            .toList();
        final groupedAnalysis = groupAnalysisActions<Map<String, dynamic>>(
          analysisActions,
          keyOf: (a) => (a['key'] ?? '').toString(),
          groupOf: (a) => (a['group'] ?? '').toString().isEmpty
              ? null
              : (a['group'] ?? '').toString(),
        );
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (lifecycleActions.isNotEmpty) ...[
              Text('Key steps', style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: AppSpacing.xs),
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.sm,
                children: [
                  for (final action in lifecycleActions)
                    FilledButton(
                      key: Key('idea_action_${action['key']}'),
                      onPressed: () => _runAction(
                        (action['key'] ?? '').toString(),
                        (action['label'] ?? action['key'] ?? '').toString(),
                      ),
                      child: Text(
                        (action['label'] ?? action['key'] ?? '').toString(),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: AppSpacing.md),
            ],
            // Grouped exactly like the Analysis results tab (BUG.102).
            for (final group in orderedAnalysisGroups(
              groupedAnalysis.keys,
            )) ...[
              Text(group, style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: AppSpacing.xs),
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.sm,
                children: [
                  for (final action in groupedAnalysis[group] ?? const [])
                    OutlinedButton(
                      key: Key('idea_action_${action['key']}'),
                      onPressed: () => _runAction(
                        (action['key'] ?? '').toString(),
                        (action['label'] ?? action['key'] ?? '').toString(),
                      ),
                      child: Text(
                        (action['label'] ?? action['key'] ?? '').toString(),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: AppSpacing.md),
            ],
          ],
        );
      },
    );
  }

  // ---------- Helpers ----------

  Future<void> _runFull(String id) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Create your app?'),
        content: const Text(
          'This will run Brief, Design and a Build preview automatically, skipping any that already exist. It may take several minutes. '
          'When the preview is ready, the checklist will guide you through writing the files, checking the app and opening it.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Run'),
          ),
        ],
      ),
    );
    if (confirm != true) return;
    try {
      await ref.read(apiClientProvider).post('/api/v1/ideas/$id/run-full');
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Brief, Design and Build preview queued. Follow the "Create your app" checklist to finish and open your app.',
            ),
          ),
        );
      }
      ref.invalidate(pipelineStatusProvider);
      await _loadDetail();
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }
  }

  Future<void> _runAction(String key, String label) async {
    final choice = await showDialog<_RunActionChoice>(
      context: context,
      builder: (ctx) => _RunActionDialog(label: label),
    );
    if (choice == null) return;
    try {
      await ref
          .read(ideasRepositoryProvider)
          .runAction(
            widget.ideaId,
            key,
            providerOverride: choice.provider,
            modelOverride: choice.model,
          );
      ref.invalidate(_actionsProvider(widget.ideaId));
      await _loadDetail();
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$label started.')));
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  Future<void> _vote(String id, int direction) async {
    setState(() => _sendingVote = true);
    try {
      final result = await ref
          .read(ideasRepositoryProvider)
          .vote(id, direction);
      if (mounted && _detail != null) {
        setState(() {
          _detail = _detail!.copyWith(
            idea: _detail!.idea.copyWith(
              netScore: result.netVotes,
              userVote: result.userVote,
              upvotes: result.upvotes,
              downvotes: result.downvotes,
            ),
          );
        });
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Vote failed — try again')),
        );
      }
    } finally {
      if (mounted) setState(() => _sendingVote = false);
    }
  }

  Future<void> _voteComment(IdeaComment comment, int direction) async {
    setState(() => _commentSendingVoteId = comment.id);
    try {
      await ref
          .read(ideasRepositoryProvider)
          .voteComment(widget.ideaId, comment.id, direction);
      // Server is authoritative: refetch the thread to pick up the new tally.
      ref.invalidate(
        _commentsProvider((id: widget.ideaId, phase: _phaseFilter)),
      );
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Vote failed — try again')),
        );
      }
    } finally {
      if (mounted) setState(() => _commentSendingVoteId = null);
    }
  }

  Future<void> _editTitle(IdeaSummary idea) async {
    final controller = TextEditingController(text: idea.promptTitle);
    final save = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Edit title'),
        content: TextField(controller: controller),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (save != true) return;
    try {
      await ref.read(ideasRepositoryProvider).updateContent(idea.id, {
        'prompt_title': controller.text.trim(),
      });
      await _loadDetail();
    } catch (_) {}
  }

  Future<void> _changeStatus(String id, String status) async {
    try {
      await ref.read(ideasRepositoryProvider).changeStatus(id, status);
      await _loadDetail();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _postComment() async {
    final text = _commentDraft.text.trim();
    if (text.isEmpty) return;
    try {
      await ref.read(ideasRepositoryProvider).postComment(widget.ideaId, text);
      _commentDraft.clear();
      ref.invalidate(
        _commentsProvider((id: widget.ideaId, phase: _phaseFilter)),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed: ${friendlyError(e)}')));
      }
    }
  }

  Future<void> _sendChat() async {
    final text = _chatDraft.text.trim();
    if (text.isEmpty) return;
    setState(() {
      _sendingChat = true;
      _streamingChatText = '';
    });
    final buffer = StringBuffer();
    final repo = ref.read(chatRepositoryProvider);
    try {
      await for (final event in repo.stream(widget.ideaId, text)) {
        final type = event['type']?.toString();
        if (type == 'delta') {
          buffer.write(event['text']?.toString() ?? '');
        } else if (type == 'reset') {
          buffer.clear();
        } else if (type == 'error') {
          throw ApiException(
            event['message']?.toString() ?? 'Chat failed.',
            statusCode: 0,
          );
        }
        if (mounted) setState(() => _streamingChatText = buffer.toString());
      }
      _chatDraft.clear();
      ref.invalidate(_chatSessionsProvider(widget.ideaId));
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Chat failed: ${friendlyError(e)}')));
      }
    } finally {
      if (mounted) {
        setState(() {
          _sendingChat = false;
          _streamingChatText = '';
        });
      }
    }
  }

  void _showAnalysis(BuildContext context, ActionResult action) {
    final md = _analysisToMarkdown(action.output);
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(
          '${_actionLabelMap[action.actionType] ?? action.actionType} v${action.version}',
        ),
        content: SizedBox(
          width: 600,
          child: SingleChildScrollView(child: MarkdownBody(text: md)),
        ),
        actions: [
          TextButton.icon(
            key: const Key('copy_analysis'),
            icon: const Icon(Icons.copy, size: 16),
            label: const Text('Copy'),
            onPressed: () => _copyMarkdown(ctx, md),
          ),
          TextButton.icon(
            key: const Key('export_analysis_md'),
            icon: const Icon(Icons.download_outlined, size: 16),
            label: const Text('Export .md'),
            onPressed: () => _exportAnalysis(ctx, md, action),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  Future<void> _copyAction(ActionResult action) =>
      _copyMarkdown(context, _analysisToMarkdown(action.output));

  Future<void> _copyMarkdown(BuildContext ctx, String md) async {
    await Clipboard.setData(ClipboardData(text: md));
    if (ctx.mounted) {
      ScaffoldMessenger.of(ctx).showSnackBar(
        const SnackBar(content: Text('Analysis copied to clipboard.')),
      );
    }
  }

  Future<void> _exportAnalysis(
    BuildContext ctx,
    String md,
    ActionResult action,
  ) async {
    final reference = _detail?.idea.referenceCode ?? 'idea';
    final filename =
        '${reference}_${action.actionType.toLowerCase()}_v${action.version}.md';
    await exportMarkdownWeb(md, filename);
    if (ctx.mounted) {
      Navigator.of(ctx).pop();
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Exported $filename')));
      }
    }
  }

  Widget _copyableLine(BuildContext context, String label, String value) {
    final shown = value.isEmpty ? '—' : value;
    return Row(
      children: [
        Expanded(child: Text('$label: $shown')),
        if (value.isNotEmpty)
          IconButton(
            tooltip: 'Copy $label',
            icon: const Icon(Icons.copy_all, size: 16),
            onPressed: () => _copyText(context, value, label),
          ),
      ],
    );
  }

  Future<void> _copyText(
    BuildContext context,
    String value,
    String label,
  ) async {
    if (value.trim().isEmpty) return;
    try {
      await Clipboard.setData(ClipboardData(text: value));
      if (context.mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('$label copied')));
      }
    } catch (_) {
      if (!context.mounted) return;
      showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(label),
          content: SizedBox(width: 500, child: SelectableText(value)),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Close'),
            ),
          ],
        ),
      );
    }
  }

  Widget _commentsList() {
    final comments = ref.watch(
      _commentsProvider((id: widget.ideaId, phase: _phaseFilter)),
    );
    return comments.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => Text('Comments failed: ${friendlyError(e)}'),
      data: (items) => Column(
        children: [
          for (final c in items) _commentTile(c, 0),
          const SizedBox(height: AppSpacing.sm),
          TextField(
            controller: _commentDraft,
            decoration: const InputDecoration(hintText: 'Add a comment...'),
          ),
          const SizedBox(height: AppSpacing.sm),
          FilledButton(onPressed: _postComment, child: const Text('Post')),
        ],
      ),
    );
  }

  Widget _commentTile(IdeaComment comment, int depth) {
    return Padding(
      padding: EdgeInsets.only(left: depth * 16.0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ListTile(
            title: Text(comment.body),
            subtitle: Text(comment.author ?? 'Unknown'),
          ),
          Padding(
            padding: const EdgeInsets.only(left: 56.0),
            child: CommentVoteControl(
              commentId: comment.id,
              netScore: comment.netScore,
              userVote: comment.userVote,
              upvotes: comment.upvotes,
              downvotes: comment.downvotes,
              busy: _commentSendingVoteId == comment.id,
              onVote: (d) => _voteComment(comment, d),
            ),
          ),
        ],
      ),
    );
  }

  static const _actionLabelMap = {
    'PRD_DOC': 'Brief',
    'DESIGN_DOC': 'Design',
    'BUILD_CODE': 'Build',
    'REFINE': 'Refine',
  };

  String _analysisSummary(Map<String, dynamic>? output) {
    if (output == null) return '';
    for (final k in ['summary', 'pitch', 'overview', 'description']) {
      final v = output[k];
      if (v is String && v.trim().isNotEmpty) return v.trim();
    }
    return '';
  }

  String _analysisToMarkdown(Map<String, dynamic>? output) =>
      resultToMarkdown(output);
}

const allowedTransitions = <String, List<String>>{
  'SPARK': ['SCOPE', 'DROP', 'FREEZE', 'ARCHIVE'],
  'SCOPE': ['MAP', 'SPARK', 'DROP', 'FREEZE', 'ARCHIVE'],
  'MAP': ['SHIP', 'SCOPE', 'DROP', 'FREEZE', 'ARCHIVE'],
  'SHIP': ['SCALE', 'MAP', 'DROP', 'FREEZE', 'ARCHIVE'],
  'SCALE': ['SHIP', 'SCOPE', 'MAP', 'DROP', 'FREEZE', 'ARCHIVE'],
  'FREEZE': ['SCALE', 'SHIP', 'MAP', 'SCOPE', 'SPARK'],
  'ARCHIVE': ['SPARK'],
  'DROP': ['SCALE', 'SHIP', 'MAP', 'SCOPE', 'SPARK'],
};

class _RunActionChoice {
  const _RunActionChoice({this.provider, this.model});

  final String? provider;
  final String? model;
}

/// Optional per-run provider/model picker (REQ.134). Leaving both on
/// Default uses the instance's model roles; either override applies to
/// this run only and accepts any configured provider.
class _RunActionDialog extends ConsumerStatefulWidget {
  const _RunActionDialog({required this.label});

  final String label;

  @override
  ConsumerState<_RunActionDialog> createState() => _RunActionDialogState();
}

class _RunActionDialogState extends ConsumerState<_RunActionDialog> {
  String? _provider;
  String _model = '';
  final _modelText = TextEditingController();
  List<String> _models = const [];
  bool _loadingModels = false;

  @override
  void dispose() {
    _modelText.dispose();
    super.dispose();
  }

  Future<void> _loadModels(String? provider) async {
    setState(() {
      _provider = provider;
      _model = '';
      _models = const [];
    });
    if (provider == null) return;
    setState(() => _loadingModels = true);
    try {
      final data = await ref
          .read(apiClientProvider)
          .get('/api/v1/ollama/models', query: {'provider': provider});
      final list = ((data as Map<String, dynamic>)['models'] as List? ?? []);
      final models = [
        for (final e in list)
          (e is Map ? (e['name'] ?? e['model'] ?? e).toString() : e.toString()),
      ];
      if (mounted) {
        setState(() {
          _models = models;
          _loadingModels = false;
        });
      }
    } catch (_) {
      if (mounted) setState(() => _loadingModels = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final explicitModel = _provider == null
        ? null
        : (_model.isNotEmpty ? _model : _modelText.text.trim());
    return AlertDialog(
      title: Text('Run ${widget.label}'),
      content: SizedBox(
        width: 420,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'This queues a background AI run. Optionally choose a provider '
              'and model for this run only; leave Default to use the '
              'instance model roles.',
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String?>(
              key: const Key('run_action_provider'),
              initialValue: _provider,
              decoration: const InputDecoration(
                labelText: 'Provider (optional)',
              ),
              items: const [
                DropdownMenuItem(value: null, child: Text('Default (role)')),
                DropdownMenuItem(value: 'ollama', child: Text('ollama')),
                DropdownMenuItem(value: 'opencode', child: Text('opencode')),
                DropdownMenuItem(value: 'openai', child: Text('openai')),
                DropdownMenuItem(value: 'anthropic', child: Text('anthropic')),
                DropdownMenuItem(value: 'gemini', child: Text('gemini')),
              ],
              onChanged: _loadingModels ? null : _loadModels,
            ),
            const SizedBox(height: 8),
            if (_provider != null && _models.isNotEmpty)
              DropdownButtonFormField<String>(
                key: const Key('run_action_model'),
                initialValue: _model,
                decoration: const InputDecoration(
                  labelText: 'Model (optional)',
                ),
                items: [
                  const DropdownMenuItem(
                    value: '',
                    child: Text('Default (role model)'),
                  ),
                  for (final m in _models)
                    DropdownMenuItem(value: m, child: Text(m)),
                ],
                onChanged: (v) => setState(() => _model = v ?? ''),
              )
            else if (_provider != null)
              TextField(
                key: const Key('run_action_model_text'),
                controller: _modelText,
                enabled: !_loadingModels,
                decoration: InputDecoration(
                  labelText: 'Model (optional)',
                  helperText: _loadingModels
                      ? 'Loading models…'
                      : 'Default uses the role model; type any model id.',
                ),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('idea_action_confirm'),
          onPressed: () => Navigator.of(
            context,
          ).pop(_RunActionChoice(provider: _provider, model: explicitModel)),
          child: const Text('Run'),
        ),
      ],
    );
  }
}
