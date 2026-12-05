/// Opens a full-page browser flow (for example the OAuth start redirect).
///
/// Stub for platforms without an out-of-app browser surface; the web build
/// provides the real implementation.
Future<bool> openExternalUrl(String url) async => false;
