import 'dart:convert';
import 'dart:typed_data';

/// A picked file: name plus raw bytes (BUG.104).
class PickedUpload {
  const PickedUpload(this.name, this.bytes);

  final String name;
  final List<int> bytes;
}

/// Browser/native file picker entry point. The web implementation
/// drives an `<input type="file">` element directly; file_picker on
/// Flutter web cannot reliably supply bytes (or even open) in this app.
Future<PickedUpload?> pickUploadFile({required String accept}) async => null;

/// Convenience wrapper for plain-text uploads (.md/.txt).
Future<PickedUpload?> pickTextFile() =>
    pickUploadFile(accept: '.md,.txt,text/markdown,text/plain');

/// Build an `accept` attribute from extensions like `['png', '.css']`.
String acceptForExtensions(List<String> extensions) {
  const mimeHints = <String, String>{
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'webp': 'image/webp',
    'ico': 'image/x-icon',
    'css': 'text/css',
    'md': 'text/markdown',
    'txt': 'text/plain',
    'json': 'application/json',
  };
  final parts = <String>[];
  final mimes = <String>{};
  for (final raw in extensions) {
    final ext = raw.toLowerCase().replaceAll('.', '');
    if (ext.isEmpty) continue;
    parts.add('.$ext');
    final mime = mimeHints[ext];
    if (mime != null) mimes.add(mime);
  }
  return [...parts, ...mimes].join(',');
}

/// Normalise the different shapes a browser FileReader can return.
List<int>? decodeTextFileResult(dynamic result) {
  if (result is String) return utf8.encode(result);
  if (result is Uint8List) return result.toList();
  if (result is List<int>) return result;
  if (result is ByteBuffer) return result.asUint8List().toList();
  return null;
}
