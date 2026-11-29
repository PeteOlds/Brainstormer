import 'dart:convert';
import 'dart:typed_data';

/// Non-web stub for the browser file picker.
class PickedUpload {
  const PickedUpload(this.name, this.bytes);

  final String name;
  final List<int> bytes;
}

/// File picker is only implemented for web; other platforms use file_picker.
Future<PickedUpload?> pickTextFile() async => null;

/// Normalise the different shapes a browser FileReader can return.
List<int>? decodeTextFileResult(dynamic result) {
  if (result is String) return utf8.encode(result);
  if (result is Uint8List) return result.toList();
  if (result is List<int>) return result;
  if (result is ByteBuffer) return result.asUint8List().toList();
  return null;
}
