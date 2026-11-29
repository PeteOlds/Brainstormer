import 'dart:convert';
import 'dart:typed_data';

import 'package:brainstormer/features/ideas/upload_picker_stub.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('decodes string, bytes and buffer reader results', () {
    expect(decodeTextFileResult('hello'), utf8.encode('hello'));
    final bytes = Uint8List.fromList(utf8.encode('world'));
    expect(decodeTextFileResult(bytes), bytes.toList());
    expect(decodeTextFileResult(bytes.buffer), bytes.toList());
    expect(decodeTextFileResult(42), isNull);
  });
}
