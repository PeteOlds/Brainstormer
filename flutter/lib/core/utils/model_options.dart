/// Parse model lists returned by `/api/v1/ollama/models` (BUG.199).
///
/// OpenCode's catalogue returns `{id: 'opencode/hy4-flash-free', name: 'Hy4.1
/// flash Free'}` objects. The friendly name belongs in the label, while the
/// `id` is what runs and allowlists must submit; slugifying the display name
/// invents a model ID the server does not have. Ollama and saved allowlists
/// return plain strings, which stay unchanged.
class ModelOption {
  const ModelOption({required this.id, required this.label});

  final String id;
  final String label;
}

List<ModelOption> parseModelOptions(List<dynamic> raw) {
  final options = <ModelOption>[];
  for (final entry in raw) {
    if (entry == null) continue;
    final ModelOption? option;
    if (entry is Map) {
      final map = entry.cast<String, dynamic>();
      final id =
          (map['id'] ?? map['model'] ?? map['name'] ?? '').toString().trim();
      final label =
          (map['name'] ?? map['id'] ?? map['model'] ?? '').toString().trim();
      option = id.isEmpty ? null : ModelOption(id: id, label: label.isEmpty ? id : label);
    } else {
      final text = entry.toString().trim();
      option = text.isEmpty ? null : ModelOption(id: text, label: text);
    }
    if (option != null) options.add(option);
  }
  return options;
}
