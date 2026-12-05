import 'dart:convert';

import 'package:brainstormer/core/network/api_client.dart';
import 'package:brainstormer/core/pipeline/pipeline_status_provider.dart';
import 'package:brainstormer/core/providers.dart';
import 'package:brainstormer/features/admin/admin_repository.dart';
import 'package:brainstormer/features/admin/backup_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'api_envelope_test.dart' show FakeAuthStore;

http.Response _ok(Object data) => http.Response(
  jsonEncode({'success': true, 'data': data}),
  200,
  headers: {'content-type': 'application/json'},
);

class _FakeBackupRepo extends AdminRepository {
  _FakeBackupRepo({required super.api});

  @override
  Future<Map<String, dynamic>> backupOverview() async => {
    'is_site_admin': true,
    'instances': <Map<String, dynamic>>[
      {'id': 'inst-1', 'number': 90, 'name': 'Site 90'},
    ],
    'files': <Map<String, dynamic>>[
      {
        'name': 'site-20261205-120000.json',
        'size': 1024,
        'modified_at': '2026-12-05T12:00:00',
      },
    ],
    'automation': {'site_backup_automated': true},
  };

  @override
  Future<Map<String, dynamic>> runSiteBackup() async => {
    'file': {
      'name': 'site-20261205-130000.json',
      'size': 2048,
      'modified_at': '2026-12-05T13:00:00',
    },
    'rows': 12,
    'checksum': 'abc',
  };

  @override
  Future<Map<String, dynamic>> updateBackupSettings({
    required bool siteBackupAutomated,
  }) async {
    return {
      'automation': {'site_backup_automated': siteBackupAutomated},
    };
  }
}

Widget _backupApp() {
  final client = ApiClient(
    baseUrl: 'http://x',
    store: FakeAuthStore(),
    httpClient: MockClient((request) async => _ok(<String, dynamic>{})),
  );
  return ProviderScope(
    overrides: [
      currentUserProvider.overrideWith(
        (ref) => <String, dynamic>{
          'id': 'u',
          'role': 'USER',
          'admin_instance_ids': ['inst-1'],
        },
      ),
      adminRepositoryProvider.overrideWith(
        (ref) => _FakeBackupRepo(api: client),
      ),
      pipelineStatusProvider.overrideWith(
        (ref) => Stream.value(PipelineStatusSnapshot.empty),
      ),
    ],
    child: const MaterialApp(home: BackupRestorePage()),
  );
}

void main() {
  testWidgets('backup restore page shows site backup actions', (tester) async {
    await tester.pumpWidget(_backupApp());
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('site_run_backup')), findsOneWidget);
    expect(find.byKey(const Key('site_download_now')), findsOneWidget);
    expect(find.byKey(const Key('automation_toggle')), findsOneWidget);
    expect(find.text('site-20261205-120000.json'), findsOneWidget);
  });

  testWidgets('run backup creates a site backup', (tester) async {
    await tester.pumpWidget(_backupApp());
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('site_run_backup')));
    await tester.pumpAndSettle();

    expect(find.textContaining('Backup created'), findsOneWidget);
  });
}
