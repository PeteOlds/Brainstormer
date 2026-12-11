import 'package:brainstormer/core/utils/upload_picker_stub.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('acceptForExtensions builds extensions plus mime hints', () {
    expect(
      acceptForExtensions(['png', 'jpg', 'jpeg', 'webp']),
      '.png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp',
    );
    expect(acceptForExtensions(['.css']), '.css,text/css');
    expect(acceptForExtensions(['md']), '.md,text/markdown');
    expect(acceptForExtensions(['json']), '.json,application/json');
    expect(acceptForExtensions([]), '');
    // Case/dots normalised, duplicates in mime set collapsed.
    expect(acceptForExtensions(['PNG', '.png']), '.png,.png,image/png');
  });

  test('decodeTextFileResult normalises FileReader shapes', () {
    expect(decodeTextFileResult('hé'), [104, 195, 169]);
    expect(decodeTextFileResult([1, 2, 3]), [1, 2, 3]);
    expect(decodeTextFileResult(null), isNull);
    expect(decodeTextFileResult(42), isNull);
  });
}
