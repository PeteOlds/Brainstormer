/// Plain-language error text for idea detail screens (BUG.191).
///
/// Raw `ApiException(404): ...` and Dart exception type names were shown
/// directly in snackbars and error banners. This helper strips those wrappers
/// while preserving the human message from the server.
String friendlyError(Object error) {
  var text = error.toString().trim();
  final api = RegExp(r'^ApiException\(\d*\)\s*:?\s*');
  if (api.hasMatch(text)) {
    text = text.replaceFirst(api, '').trim();
  } else if (text.startsWith('ApiException(') && text.endsWith(')')) {
    var inner = text.substring('ApiException('.length, text.length - 1);
    final marker = inner.indexOf('): ');
    if (marker >= 0) {
      inner = inner.substring(marker + 3);
    }
    text = inner.trim();
  }
  text = text.replaceAll(RegExp(r'(?:^|:\s*)ClientException:\s*'), ': ');
  text = text.replaceAll(RegExp(r'(?:^|:\s*)ProviderError:\s*'), ': ');
  text = text.replaceFirst(RegExp(r'^:\s*'), '');
  text = text.replaceFirst(RegExp(r'^Exception:\s*'), '');
  if (text.isEmpty) return 'Something went wrong. Please try again.';
  return text;
}
