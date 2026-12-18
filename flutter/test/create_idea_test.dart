import 'package:brainstormer/features/ideas/create_idea_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('BUG.160: pasted content is not capped at 2000 chars', (
    tester,
  ) async {
    await tester.pumpWidget(
      const ProviderScope(child: MaterialApp(home: CreateIdeaPage())),
    );
    final field = find.byKey(const Key('create_idea_content'));
    expect(field, findsOneWidget);
    expect(tester.widget<TextField>(field).maxLength, isNull);

    final stories = List.generate(
      300,
      (i) => 'US-${i + 1}: As a user I want ...',
    ).join('\n');
    expect(stories.length, greaterThan(2000));
    await tester.enterText(field, stories);
    expect(
      tester.widget<TextField>(field).controller!.text,
      stories,
      reason: 'Pasted user stories must be kept in full, not truncated.',
    );
  });
}
