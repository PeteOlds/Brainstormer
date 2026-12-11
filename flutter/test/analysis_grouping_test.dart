import 'package:brainstormer/features/ideas/idea_detail_page.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('groupAnalysisActions (BUG.102)', () {
    test('registry group from payload wins over fallback', () {
      final grouped = groupAnalysisActions<Map<String, dynamic>>(
        [
          {'key': 'COMPETITORS', 'group': 'Market & Competition'},
          {'key': 'SWOT'},
          {'key': 'MYSTERY_ACTION'},
        ],
        keyOf: (a) => a['key'].toString(),
        groupOf: (a) => a['group']?.toString(),
      );
      expect(grouped.keys, contains('Market & Competition'));
      expect(
        grouped['Market & Competition']!.single['key'],
        'COMPETITORS',
      );
      // No payload group -> fallback map.
      expect(grouped['Internal Capability & Business Model Viability']!.single['key'], 'SWOT');
      // Unknown everywhere -> Other analyses.
      expect(grouped['Other analyses']!.single['key'], 'MYSTERY_ACTION');
    });

    test('canonical order puts Market before Risk and Other last', () {
      expect(
        orderedAnalysisGroups([
          'Other analyses',
          'Negative & Risk',
          'Market & Competition',
          'Idea Refinement & Definition',
        ]),
        [
          'Idea Refinement & Definition',
          'Market & Competition',
          'Negative & Risk',
          'Other analyses',
        ],
      );
    });

    test('every registry fallback key maps to a canonical group', () {
      for (final entry in analysisGroupFallbacks.entries) {
        expect(
          analysisGroupOrder,
          contains(entry.value),
          reason: entry.key,
        );
      }
    });
  });
}
