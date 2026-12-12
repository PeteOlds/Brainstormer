import 'package:brainstormer/features/ideas/idea_detail_page.dart';
import 'package:brainstormer/features/ideas/idea_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('REQ.131 analysis title', () {
    ActionResult result({
      String? provider,
      String? model,
      bool current = true,
      int version = 2,
    }) => ActionResult(
      id: 'r1',
      actionType: 'COMPETITORS',
      version: version,
      isCurrent: current,
      providerUsed: provider,
      modelUsed: model,
    );

    test('shows provider and model after the version', () {
      expect(
        analysisTitle(
          result(provider: 'ollama', model: 'llama3:8b'),
          'Competitor Analysis',
        ),
        'Competitor Analysis v2 · ollama · llama3:8b (current)',
      );
    });

    test('omits missing segments and (current) when not current', () {
      expect(analysisTitle(result(model: 'llama3:8b'), 'SWOT'), 'SWOT v2 · llama3:8b (current)');
      expect(
        analysisTitle(result(provider: 'ollama', current: false), 'SWOT'),
        'SWOT v2 · ollama',
      );
      expect(analysisTitle(result(current: false), 'SWOT'), 'SWOT v2');
    });

    test('parses provider_used/model_used from API JSON', () {
      final parsed = ActionResult.fromJson({
        'id': 'r1',
        'action_type': 'SWOT',
        'version': 3,
        'is_current': true,
        'provider_used': 'openai',
        'model_used': 'gpt-x',
        'output': <String, dynamic>{},
      });
      expect(parsed.providerUsed, 'openai');
      expect(parsed.modelUsed, 'gpt-x');
    });
  });
}
