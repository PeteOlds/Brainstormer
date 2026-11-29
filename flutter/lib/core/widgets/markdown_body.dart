import 'package:flutter/material.dart';

/// Minimal, dependency-free rendering for the Markdown-ish text our AI
/// prompts produce: `##` headings, `-` bullets and `**bold**` spans.
/// Unknown text is rendered as-is, so a new prompt field is never hidden.

enum MarkdownKind { heading, bullet, text, space }

class MarkdownBlock {
  const MarkdownBlock(this.kind, this.text);
  final MarkdownKind kind;
  final String text;
}

List<MarkdownBlock> parseMarkdown(String source) {
  final blocks = <MarkdownBlock>[];
  for (final raw in source.split('\n')) {
    final line = raw.trimRight();
    if (line.trim().isEmpty) {
      blocks.add(const MarkdownBlock(MarkdownKind.space, ''));
    } else if (line.startsWith('## ')) {
      blocks.add(MarkdownBlock(MarkdownKind.heading, line.substring(3).trim()));
    } else if (line.startsWith('- ')) {
      blocks.add(MarkdownBlock(MarkdownKind.bullet, line.substring(2).trim()));
    } else {
      blocks.add(MarkdownBlock(MarkdownKind.text, line.trim()));
    }
  }
  return blocks;
}

Widget styledMarkdownText(String text, {TextStyle? style}) {
  final parts = text.split('**');
  final spans = <TextSpan>[];
  for (var i = 0; i < parts.length; i++) {
    if (parts[i].isEmpty) continue;
    spans.add(
      TextSpan(
        text: parts[i],
        style: i.isOdd ? const TextStyle(fontWeight: FontWeight.bold) : null,
      ),
    );
  }
  return Text.rich(TextSpan(children: spans, style: style));
}

class MarkdownBody extends StatelessWidget {
  const MarkdownBody({super.key, required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final block in parseMarkdown(text))
          switch (block.kind) {
            MarkdownKind.space => const SizedBox(height: 8),
            MarkdownKind.heading => Padding(
                padding: const EdgeInsets.only(top: 8, bottom: 4),
                child: styledMarkdownText(
                  block.text,
                  style: theme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
                ),
              ),
            MarkdownKind.bullet => Padding(
                padding: const EdgeInsets.only(left: 8, bottom: 2),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('• '),
                    Expanded(child: styledMarkdownText(block.text, style: theme.bodyMedium)),
                  ],
                ),
              ),
            MarkdownKind.text => Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: styledMarkdownText(block.text, style: theme.bodyMedium),
              ),
          },
      ],
    );
  }
}
