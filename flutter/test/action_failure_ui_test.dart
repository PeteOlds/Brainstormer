import 'package:brainstormer/features/ideas/friendly_errors.dart';
import 'package:brainstormer/features/ideas/idea_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('friendlyError (BUG.191)', () {
    test('strips ApiException wrappers', () {
      expect(
        friendlyError('ApiException(404): This idea has no embedding yet.'),
        'This idea has no embedding yet.',
      );
      expect(
        friendlyError('ApiException(0): Network error: ClientException: Failed to fetch'),
        'Network error: Failed to fetch',
      );
      expect(friendlyError('ProviderError: Model unavailable: opencode/x'),
          'Model unavailable: opencode/x');
    });
  });

  group('IdeaDetail.actionFailures', () {
    test('parses plain-language failures from detail payload', () {
      final detail = IdeaDetail.fromJson({
        'idea': {
          'id': 'abc',
          'reference_code': 'IDEA-1',
          'prompt_title': 'P',
          'status': 'SHIP',
        },
        'running_actions': ['BUILD_CODE'],
        'action_failures': [
          {
            'action_type': 'BUILD_CODE',
            'error': 'Model unavailable: opencode/nope',
            'provider': 'opencode',
          },
        ],
      });
      expect(detail.runningActions, ['BUILD_CODE']);
      expect(detail.actionFailures, hasLength(1));
      expect(detail.actionFailures.first.actionType, 'BUILD_CODE');
      expect(detail.actionFailures.first.error, contains('Model unavailable'));
      expect(detail.actionFailures.first.hasCurrentResult, isFalse);
    });

    test('IDEA-5799: interrupted rebuild reports current healthy artefact', () {
      final detail = IdeaDetail.fromJson({
        'idea': {
          'id': 'abc',
          'reference_code': 'IDEA-5799',
          'prompt_title': 'CVS Importer',
          'status': 'SCALE',
        },
        'action_failures': [
          {
            'action_type': 'BUILD_CODE',
            'error': 'The background task was interrupted.',
            'has_current_result': true,
            'current_version': 3,
            'current_verified': true,
          },
        ],
      });
      final failure = detail.actionFailures.first;
      expect(failure.hasCurrentResult, isTrue);
      expect(failure.currentVersion, 3);
      expect(failure.currentVerified, isTrue);
    });
  });
}
