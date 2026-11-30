import 'package:brainstormer/core/pipeline/pipeline_status_provider.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('parses the compact server aggregate', () {
    final snapshot = PipelineStatusSnapshot.fromJson({
      'idea_runs': [
        {
          'run_id': 'r1',
          'idea_id': 'i1',
          'reference_code': 'IDEA-1001',
          'prompt_title': 'Idea',
          'status': 'PENDING',
        },
      ],
      'release_runs': [
        {
          'release_id': 'rel1',
          'parent_idea_id': 'i2',
          'name': 'Release 2.0',
          'status': 'running',
          'phase': 'build',
          'total': 4,
          'counts': {'prd': 4, 'design': 4, 'build': 2},
        },
      ],
    });

    expect(snapshot.ideaRuns.single.referenceCode, 'IDEA-1001');
    expect(snapshot.releaseRuns.single.total, 4);
  });

  test('parses per-step timeline and parent error', () {
    final snapshot = PipelineStatusSnapshot.fromJson({
      'idea_runs': [
        {
          'run_id': 'r1',
          'idea_id': 'i1',
          'reference_code': 'IDEA-10986',
          'prompt_title': 'Idea',
          'status': 'RUNNING',
          'phase': 'Build',
          'steps': [
            {
              'run_id': 's1',
              'action_type': 'PRD_DOC',
              'status': 'SUCCESS',
              'duration_seconds': 12.5,
            },
            {
              'run_id': 's2',
              'action_type': 'BUILD_CODE',
              'status': 'FAILED',
              'error': 'No build repo matched this run\'s target',
            },
          ],
        },
      ],
      'release_runs': [],
    });
    final run = snapshot.ideaRuns.single;
    expect(run.steps.length, 2);
    expect(run.steps.first.label, 'Brief');
    expect(run.steps.last.label, 'Build');
    expect(run.steps.last.status, 'FAILED');
    expect(run.steps.first.durationSeconds, 12.5);
  });

  test('includes the current phase in running labels', () {
    expect(
      ideaPipelineStatusLabel(
        const IdeaPipelineRun(
          runId: 'r',
          ideaId: 'i',
          referenceCode: 'IDEA-4794',
          promptTitle: 'Idea',
          status: 'RUNNING',
          phase: 'Design',
        ),
      ),
      'Full pipeline running — IDEA-4794: Design',
    );
  });

  test('formats terminal pipeline labels', () {
    for (final entry in {'SUCCESS': 'finished', 'FAILED': 'failed'}.entries) {
      expect(
        ideaPipelineStatusLabel(
          IdeaPipelineRun(
            runId: 'r',
            ideaId: 'i',
            referenceCode: 'IDEA-1',
            promptTitle: 'Idea',
            status: entry.key,
          ),
        ),
        'Full pipeline ${entry.value} — IDEA-1',
      );
    }
  });

  test('formats queued, running and stopping labels', () {
    expect(
      ideaPipelineStatusLabel(
        const IdeaPipelineRun(
          runId: 'r',
          ideaId: 'i',
          referenceCode: 'IDEA-1',
          promptTitle: 'Idea',
          status: 'PENDING',
        ),
      ),
      'Full pipeline queued — IDEA-1',
    );
    expect(
      releasePipelineStatusLabel(
        const ReleasePipelineRun(
          releaseId: 'r',
          parentIdeaId: 'i',
          name: 'Release 1.0',
          status: 'running',
          phase: 'prd',
          total: 2,
          counts: {'prd': 1},
        ),
      ),
      'Release pipeline running — Release 1.0 · Brief (1/2)',
    );
    expect(
      releasePipelineStatusLabel(
        const ReleasePipelineRun(
          releaseId: 'r',
          parentIdeaId: 'i',
          name: 'Release 1.0',
          status: 'stopping',
          phase: 'test',
        ),
      ),
      'Release pipeline stopping — Release 1.0 · Test',
    );
  });
}
