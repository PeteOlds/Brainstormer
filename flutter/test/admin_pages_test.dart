import 'package:brainstormer/core/pipeline/pipeline_status_provider.dart';
import 'package:brainstormer/core/providers.dart';
import 'package:brainstormer/features/admin/admin_pages.dart';
import 'package:brainstormer/features/admin/admin_repository.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

Widget _adminPage(Map<String, dynamic> user) => ProviderScope(
  overrides: [
    currentUserProvider.overrideWith((ref) => user),
    adminStatsProvider.overrideWith(
      (ref) async => {'ideas': {}, 'prompts': {}, 'users': {}},
    ),
    adminHealthProvider.overrideWith((ref) async => <String, dynamic>{}),
    pipelineStatusProvider.overrideWith(
      (ref) => Stream.value(PipelineStatusSnapshot.empty),
    ),
  ],
  child: const MaterialApp(home: AdminPage()),
);

void main() {
  testWidgets('instance admin does not see Internal AI Prompts', (tester) async {
    await tester.pumpWidget(_adminPage({
      'id': 'u',
      'role': 'USER',
      'admin_instance_ids': ['site-90'],
    }));
    await tester.pumpAndSettle();
    expect(find.text('Internal AI Prompts'), findsNothing);
  });

  testWidgets('site admin sees Internal AI Prompts', (tester) async {
    await tester.pumpWidget(_adminPage({
      'id': 'u',
      'role': 'USER',
      'is_site_admin': true,
    }));
    await tester.pumpAndSettle();
    expect(find.text('Internal AI Prompts'), findsOneWidget);
  });
}
