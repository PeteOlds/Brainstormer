import 'package:brainstormer/features/ideas/idea_detail_page.dart';
import 'package:brainstormer/features/ideas/idea_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('REQ.138: isActionStale checks current pipeline artefacts only', () {
    final detail = IdeaDetail.fromJson({
      'idea': {'id': 'x', 'reference_code': 'IDEA-1234'},
      'actions': [
        {
          'id': 'a1',
          'action_type': 'PRD_DOC',
          'version': 1,
          'is_current': false,
          'stale': true,
        },
        {
          'id': 'a2',
          'action_type': 'PRD_DOC',
          'version': 2,
          'is_current': true,
          'stale': false,
        },
        {
          'id': 'a3',
          'action_type': 'BUILD_CODE',
          'version': 1,
          'is_current': true,
          'stale': true,
        },
        {
          'id': 'a4',
          'action_type': 'REFINE',
          'version': 1,
          'is_current': true,
          'stale': false,
        },
      ],
    });
    expect(isActionStale(detail, 'PRD_DOC'), isFalse);
    expect(isActionStale(detail, 'DESIGN_DOC'), isFalse);
    expect(isActionStale(detail, 'BUILD_CODE'), isTrue);
  });

  testWidgets('REQ.138: stale banner warns without blocking actions',
      (tester) async {
    var regenerated = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StaleArtefactBanner(
            actionKey: 'PRD_DOC',
            label: 'Brief',
            onRegenerate: () => regenerated++,
          ),
        ),
      ),
    );
    expect(find.byKey(const Key('prd_doc_stale_banner')), findsOneWidget);
    expect(
      find.text('Stale — based on an earlier version of this idea'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('prd_doc_regenerate')), findsOneWidget);
    await tester.tap(find.byKey(const Key('prd_doc_regenerate')));
    expect(regenerated, 1);
  });
}
