import 'package:brainstormer/features/ideas/idea_detail_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _Harness extends StatefulWidget {
  const _Harness({required this.content});

  final String content;

  @override
  State<_Harness> createState() => _HarnessState();
}

class _HarnessState extends State<_Harness> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) => MaterialApp(
    home: Scaffold(
      body: SingleChildScrollView(
        child: IdeaContentSection(
          content: widget.content,
          expanded: _expanded,
          onToggle: () => setState(() => _expanded = !_expanded),
        ),
      ),
    ),
  );
}

void main() {
  testWidgets('BUG.162: full content is available via the toggle', (
    tester,
  ) async {
    final full = List.generate(
      40,
      (i) => 'US-${i + 1}: acceptance criteria',
    ).join('\n');
    await tester.pumpWidget(_Harness(content: full));

    expect(find.byKey(const Key('idea_content_toggle')), findsOneWidget);
    final preview = tester
        .widget<SelectableText>(find.byKey(const Key('idea_content')))
        .data!;
    expect(preview.length, lessThan(full.length));
    expect(preview.endsWith('…'), isTrue);

    await tester.tap(find.byKey(const Key('idea_content_toggle')));
    await tester.pump();
    expect(
      tester.widget<SelectableText>(find.byKey(const Key('idea_content'))).data,
      full,
    );
    expect(find.text('Show less'), findsOneWidget);
  });

  testWidgets('short content needs no toggle', (tester) async {
    await tester.pumpWidget(const _Harness(content: 'A short pitch.'));
    expect(find.text('A short pitch.'), findsOneWidget);
    expect(find.byKey(const Key('idea_content_toggle')), findsNothing);
  });
}
