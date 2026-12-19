import 'package:brainstormer/features/ideas/idea_detail_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('REQ.139: repair button labels and disabled states', (
    tester,
  ) async {
    var pressed = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: FixFailingTestsButton(
            busy: false,
            repairing: false,
            onPressed: () => pressed++,
          ),
        ),
      ),
    );
    expect(find.byKey(const Key('fix_failing_tests')), findsOneWidget);
    expect(find.text('Fix failing tests'), findsOneWidget);
    await tester.tap(find.byKey(const Key('fix_failing_tests')));
    expect(pressed, 1);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: FixFailingTestsButton(
            busy: true,
            repairing: true,
            onPressed: () => pressed++,
          ),
        ),
      ),
    );
    expect(find.text('Queuing repair...'), findsOneWidget);
    await tester.tap(find.byKey(const Key('fix_failing_tests')));
    expect(pressed, 1, reason: 'busy button must not enqueue twice');
  });
}
