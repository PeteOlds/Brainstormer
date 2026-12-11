import 'dart:async';
// ignore: avoid_web_libraries_in_flutter, deprecated_member_use
import 'dart:html' as html;

import 'upload_picker_stub.dart' show PickedUpload, decodeTextFileResult;

export 'upload_picker_stub.dart'
    show PickedUpload, acceptForExtensions, decodeTextFileResult;

/// Browser-native picker: file_picker cannot always supply bytes on web
/// (and may not open at all — BUG.104). Drives a real file input so the
/// OS chooser appears in direct response to the button tap.
Future<PickedUpload?> pickUploadFile({required String accept}) async {
  final input = html.FileUploadInputElement()..accept = accept;
  html.document.body?.append(input);
  input.click();

  final completer = Completer<PickedUpload?>();
  input.onChange.listen((_) {
    final files = input.files;
    if (files == null || files.isEmpty) {
      input.remove();
      completer.complete(null);
      return;
    }
    final file = files.first;
    final reader = html.FileReader();
    final bytesDone = Completer<List<int>?>();
    reader.onLoadEnd.listen((_) {
      bytesDone.complete(decodeTextFileResult(reader.result));
    });
    reader.readAsArrayBuffer(file);
    bytesDone.future.then((bytes) {
      input.remove();
      completer.complete(bytes == null ? null : PickedUpload(file.name, bytes));
    });
  });
  return completer.future;
}

/// Convenience wrapper for plain-text uploads (.md/.txt).
Future<PickedUpload?> pickTextFile() =>
    pickUploadFile(accept: '.md,.txt,text/markdown,text/plain');
