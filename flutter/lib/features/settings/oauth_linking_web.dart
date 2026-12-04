// ignore: avoid_web_libraries_in_flutter, deprecated_member_use
import 'dart:html' as html;

/// Browser tab for full-page flows such as the OAuth start redirect.
Future<bool> openExternalUrl(String url) async {
  final dynamic win = html.window.open(url, '_blank');
  return win != null;
}
