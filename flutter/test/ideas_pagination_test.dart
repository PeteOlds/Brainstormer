import 'package:brainstormer/features/ideas/ideas_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  Widget host(Widget child) => MaterialApp(home: Scaffold(body: child));

  testWidgets('pagination bar shows page X of Y and fires callbacks', (
    tester,
  ) async {
    var prev = 0;
    var next = 0;
    await tester.pumpWidget(
      host(
        IdeasPaginationBar(
          page: 2,
          pages: 5,
          total: 97,
          onPrevious: () => prev++,
          onNext: () => next++,
        ),
      ),
    );

    expect(find.text('Page 2 of 5 · 97 matching ideas'), findsOneWidget);
    await tester.tap(find.byKey(const Key('ideas_next_page')));
    await tester.tap(find.byKey(const Key('ideas_prev_page')));
    expect(next, 1);
    expect(prev, 1);
  });

  testWidgets('pagination buttons disable at bounds (BUG.111)', (tester) async {
    await tester.pumpWidget(
      host(
        IdeasPaginationBar(
          page: 1,
          pages: 3,
          total: 40,
          onPrevious: () {},
          onNext: () {},
        ),
      ),
    );
    final prevButton = tester.widget<TextButton>(
      find.byKey(const Key('ideas_prev_page')),
    );
    final nextButton = tester.widget<TextButton>(
      find.byKey(const Key('ideas_next_page')),
    );
    expect(prevButton.onPressed, isNull);
    expect(nextButton.onPressed, isNotNull);

    await tester.pumpWidget(
      host(
        IdeasPaginationBar(
          page: 3,
          pages: 3,
          total: 40,
          onPrevious: () {},
          onNext: () {},
        ),
      ),
    );
    expect(
      tester
          .widget<TextButton>(find.byKey(const Key('ideas_next_page')))
          .onPressed,
      isNull,
    );
  });
}
