import 'package:brainstormer/core/utils/model_options.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('BUG.199: OpenCode catalogue uses id as value and name as label', () {
    final options = parseModelOptions([
      {'id': 'opencode/hy4-flash-free', 'name': 'Hy4.1 flash Free'},
      {'id': 'opencode/big-pickle', 'name': 'Big Pickle'},
    ]);
    expect(options.map((m) => m.id).toList(), [
      'opencode/hy4-flash-free',
      'opencode/big-pickle',
    ]);
    expect(options.first.label, 'Hy4.1 flash Free');
  });

  test('plain strings from Ollama and allowlists pass through', () {
    final options = parseModelOptions(['qwen2.5-coder:7b-instruct', '', null]);
    expect(options.map((m) => m.id).toList(), ['qwen2.5-coder:7b-instruct']);
    expect(options.first.label, 'qwen2.5-coder:7b-instruct');
  });

  test('map entries with only a model key still work', () {
    final options = parseModelOptions([
      {'model': 'llama3:8b'},
    ]);
    expect(options.single.id, 'llama3:8b');
    expect(options.single.label, 'llama3:8b');
  });
}
