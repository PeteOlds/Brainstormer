import 'package:brainstormer/features/ideas/idea_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('IdeaSummary', () {
    test('parses the list payload', () {
      final idea = IdeaSummary.fromJson({
        'id': 'abc',
        'reference_code': 'IDEA-0001',
        'prompt_title': 'P',
        'status': 'SPARK',
        'comments_count': 2,
        'upvotes_count': 3,
        'downvotes_count': 1,
        'net_votes': 2,
        'user_vote': 1,
        'structured_content': {'elevator_pitch': 'Pitch!'},
        'actions_run': ['REFINE'],
      });
      expect(idea.referenceCode, 'IDEA-0001');
      expect(idea.summary, 'Pitch!');
      expect(idea.netScore, 2);
      expect(idea.userVote, 1);
      expect(idea.actionsRun, ['REFINE']);
    });

    test('BUG.162: detail payload keeps full content, list uses excerpt', () {
      final long = 'US-01: ${'x' * 2000}';
      final detail = IdeaSummary.fromJson({
        'id': 'x',
        'reference_code': 'IDEA-5132',
        'prompt_title': 'P',
        'status': 'SCOPE',
        'summary': 'first 6 lines...',
        'content': long,
      });
      expect(detail.content, long);
      expect(detail.summary, 'first 6 lines...');

      final list = IdeaSummary.fromJson({
        'id': 'x',
        'reference_code': 'IDEA-5132',
        'prompt_title': 'P',
        'status': 'SCOPE',
        'summary': 'first 6 lines...',
      });
      expect(list.content, isNull);
      expect(list.summary, 'first 6 lines...');
    });

    test('falls back gracefully on sparse payloads', () {
      final idea = IdeaSummary.fromJson({'id': 'x'});
      expect(idea.status, 'SPARK');
      expect(idea.summary, isNull);
      expect(idea.commentCount, 0);
    });

    test('BUG.186 / REQ.138: parses parent and staleness fields', () {
      final idea = IdeaSummary.fromJson({
        'id': 'c1',
        'reference_code': 'IDEA-3553',
        'prompt_title': 'Error on Upload',
        'status': 'BUGFIX',
        'parent_id': 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        'parent_reference_code': 'IDEA-11334',
        'parent_title': 'CSV Visualiser',
        'child_kind': 'bugfix',
        'content_edited_at': '2026-12-29T10:00:00+00:00',
      });
      expect(idea.parentReferenceCode, 'IDEA-11334');
      expect(idea.parentTitle, 'CSV Visualiser');
      expect(idea.childKind, 'bugfix');
      expect(idea.contentEditedAt, '2026-12-29T10:00:00+00:00');
    });

    test('ignores a non-numeric user_vote instead of throwing', () {
      // Regression: the detail endpoint once sent the viewer's user id here.
      // Casting a UUID to num? crashed the whole detail page.
      final idea = IdeaSummary.fromJson({
        'id': 'a8ea58fa-821b-4c28-ace9-8963d122ba11',
        'user_vote': 'a8ea58fa-821b-4c28-ace9-8963d122ba11',
        'comments_count': '3',
        'net_votes': 'oops',
      });
      expect(idea.userVote, isNull);
      expect(idea.commentCount, 0);
      expect(idea.netScore, 0);
    });
  });

  group('IdeaDetail', () {
    test('tolerates malformed sections', () {
      final detail = IdeaDetail.fromJson({
        'idea': {'id': 'x', 'reference_code': 'IDEA-1'},
        'actions': [
          1,
          {'id': 'a', 'action_type': 'REFINE', 'version': 'two'},
        ],
        'edit_history': 'not-a-list',
      });
      expect(detail.idea.referenceCode, 'IDEA-1');
      expect(detail.actions, hasLength(1));
      expect(detail.actions.single.version, 1);
      expect(detail.editHistory, isEmpty);
    });

    test('REQ.138: parses stale and stale_reason on action results', () {
      final detail = IdeaDetail.fromJson({
        'idea': {'id': 'x', 'reference_code': 'IDEA-1'},
        'actions': [
          {
            'id': 'a1',
            'action_type': 'PRD_DOC',
            'version': 1,
            'stale': true,
            'stale_reason': 'Idea content was edited after this result was produced.',
          },
          {'id': 'a2', 'action_type': 'BUILD_CODE', 'version': 2},
        ],
      });
      expect(detail.actions.first.stale, isTrue);
      expect(
        detail.actions.first.staleReason,
        contains('Idea content was edited'),
      );
      expect(detail.actions.last.stale, isFalse);
      expect(detail.actions.last.staleReason, isNull);
    });
  });

  group('freezed value semantics', () {
    test('equal payloads compare equal, copyWith diverges', () {
      final payload = {
        'id': 'x',
        'reference_code': 'IDEA-1',
        'prompt_title': 'P',
        'status': 'SPARK',
      };
      final a = IdeaSummary.fromJson(payload);
      final b = IdeaSummary.fromJson(Map<String, dynamic>.from(payload));
      expect(a, equals(b));
      expect(a.copyWith(status: 'MAP'), isNot(equals(a)));
    });
  });

  group('IdeaComment', () {
    test('parses comment vote fields', () {
      final comment = IdeaComment.fromJson({
        'id': 'c1',
        'body': 'Nice idea',
        'author': 'ada@test.com',
        'user_vote': 1,
        'upvotes_count': 2,
        'downvotes_count': 1,
        'net_votes': 1,
      });
      expect(comment.id, 'c1');
      expect(comment.body, 'Nice idea');
      expect(comment.userVote, 1);
      expect(comment.upvotes, 2);
      expect(comment.downvotes, 1);
      expect(comment.netScore, 1);
    });

    test('defaults comment vote fields when the payload lacks them', () {
      final comment = IdeaComment.fromJson({'id': 'c2', 'body': 'hi'});
      expect(comment.userVote, isNull);
      expect(comment.upvotes, 0);
      expect(comment.downvotes, 0);
      expect(comment.netScore, 0);
    });
  });

  group('allowedTransitions (client mirror)', () {
    test('matches the server matrix for key moves', () {
      expect(allowedTransitions['SPARK'], contains('SCOPE'));
      expect(allowedTransitions['SPARK'], isNot(contains('SHIP')));
      expect(allowedTransitions['SHIP'], contains('SCALE'));
      expect(allowedTransitions['ARCHIVE'], isEmpty);
      expect(ideaStatuses, hasLength(8));
    });
  });
}
