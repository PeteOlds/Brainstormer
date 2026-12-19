import 'package:brainstormer/features/ideas/idea_detail_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('BUG.168: applied repairs are labelled and hidden after write', (
    tester,
  ) async {
    const warnings = [
      'Added missing dependency Pillow',
      'added db.create_all()',
    ];
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: BuildRepairWarnings(written: false, warnings: warnings),
        ),
      ),
    );
    expect(find.byKey(const Key('build_repair_warnings')), findsOneWidget);
    expect(
      find.text('Auto-repairs applied: ${warnings.join('; ')}'),
      findsOneWidget,
    );
    expect(find.textContaining('Dependency warnings'), findsNothing);

    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: BuildRepairWarnings(written: true, warnings: warnings),
        ),
      ),
    );
    expect(find.byKey(const Key('build_repair_warnings')), findsNothing);
  });
}
