import 'package:brainstormer/core/widgets/markdown_body.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('parses headings, bullets and plain text', () {
    final blocks = parseMarkdown('## Channels\n- item **bold**\nplain text\n');
    expect(blocks.map((b) => b.kind), [
      MarkdownKind.heading,
      MarkdownKind.bullet,
      MarkdownKind.text,
      MarkdownKind.space,
    ]);
    expect(blocks.first.text, 'Channels');
    expect(blocks[1].text, 'item **bold**');
  });

  testWidgets('renders headings without visible ## markers', (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(body: MarkdownBody(text: '## Channels\n- **Key** partner')),
      ),
    );
    expect(find.text('## Channels'), findsNothing);
    expect(find.text('Channels'), findsOneWidget);
    expect(find.textContaining('Key'), findsOneWidget);
  });
}
