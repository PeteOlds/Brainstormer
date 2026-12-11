import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:file_picker/file_picker.dart';

import '../../core/theme/tokens.dart';
import '../../core/widgets/app_shell.dart';
import '../../core/utils/upload_picker_stub.dart'
    if (dart.library.html) '../../core/utils/upload_picker_web.dart';
import 'admin_repository.dart';

/// Backup & Restore admin page. Site admins manage site-wide backups;
/// instance admins manage their instance's backups (manual only).
class BackupRestorePage extends ConsumerStatefulWidget {
  const BackupRestorePage({super.key});

  @override
  ConsumerState<BackupRestorePage> createState() => _BackupRestorePageState();
}

class _BackupRestorePageState extends ConsumerState<BackupRestorePage> {
  bool _loading = true;
  bool _busy = false;
  bool _restoring = false;
  bool _siteAdmin = false;
  bool _automated = true;
  bool _verified = false;
  String? _error;
  String? _notice;
  Map<String, dynamic>? _overview;
  List<Map<String, dynamic>> _files = const [];
  List<int> _pendingBytes = const <int>[];
  String _pendingName = '';
  String? _selectedInstanceId;
  int? _selectedInstanceNumber;

  final _confirm = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _confirm.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final overview = await ref.read(adminRepositoryProvider).backupOverview();
      if (!mounted) return;
      final automationRaw = overview['automation'];
      final automation = automationRaw is Map
          ? automationRaw.cast<String, dynamic>()
          : const <String, dynamic>{};
      setState(() {
        _overview = overview;
        _siteAdmin = overview['is_site_admin'] == true;
        _automated = automation['site_backup_automated'] == true;
        _files = [
          for (final e in (overview['files'] as List? ?? const []))
            if (e is Map) Map<String, dynamic>.from(e),
        ];
        _loading = false;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _loading = false;
          _error = e.toString();
        });
      }
    }
  }

  Future<void> _runBackup() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await ref.read(adminRepositoryProvider).runSiteBackup();
      if (!mounted) return;
      setState(() {
        _busy = false;
        _notice = 'Backup created: ${result['file']?['name'] ?? ''}';
      });
      await _load();
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.toString();
        });
      }
    }
  }

  Future<void> _toggleAutomation(bool value) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref
          .read(adminRepositoryProvider)
          .updateBackupSettings(siteBackupAutomated: value);
      if (!mounted) return;
      setState(() {
        _busy = false;
        _automated = value;
        _notice = value
            ? 'Daily site backup enabled.'
            : 'Daily site backup paused.';
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.toString();
        });
      }
    }
  }

  Future<void> _downloadNow() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final bytes = await ref
          .read(adminRepositoryProvider)
          .downloadSiteBackup();
      if (!mounted) return;
      setState(() {
        _busy = false;
        _notice = 'Site backup downloaded (${bytes.length} bytes)';
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.toString();
        });
      }
    }
  }

  Future<void> _downloadFile(String name) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final bytes = await ref
          .read(adminRepositoryProvider)
          .downloadBackupFile(name);
      if (!mounted) return;
      setState(() {
        _busy = false;
        _notice = 'Backup file downloaded: $name (${bytes.length} bytes)';
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.toString();
        });
      }
    }
  }

  /// Pick a local backup file (web uses the browser input, native uses the
  /// file picker).
  Future<void> _pickFile() async {
    List<int>? bytes;
    String name = '';
    if (kIsWeb) {
      // Backup bundles are JSON — accept must say so (BUG.104).
      final picked = await pickUploadFile(
        accept: acceptForExtensions(['json']),
      );
      bytes = picked?.bytes;
      name = picked?.name ?? '';
    } else {
      final result = await FilePicker.platform.pickFiles(
        type: FileType.custom,
        allowedExtensions: ['json'],
        withData: true,
      );
      final file = result == null || result.files.isEmpty
          ? null
          : result.files.first;
      bytes = file?.bytes;
      name = file?.name ?? '';
    }
    if (bytes == null) return;
    final List<int> pickedBytes = bytes;
    setState(() {
      _pendingBytes = pickedBytes;
      _pendingName = name;
      _verified = false;
      _notice = null;
    });
  }

  Future<void> _verify() async {
    if (_pendingBytes.isEmpty) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final repo = ref.read(adminRepositoryProvider);
      final result = _siteAdmin
          ? await repo.verifySiteBackup(
              bytes: _pendingBytes,
              filename: _pendingName,
            )
          : await repo.verifyInstanceBackup(
              _selectedInstanceId ?? '',
              bytes: _pendingBytes,
              filename: _pendingName,
            );
      if (!mounted) return;
      setState(() {
        _busy = false;
        _verified = true;
        _notice =
            'Backup verified: ${result['manifest']?['name'] ?? _pendingName}';
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _verified = false;
          _error = e.toString();
        });
      }
    }
  }

  Future<void> _restoreSite() async {
    final confirmText = _confirm.text.trim();
    if (confirmText.toUpperCase() != 'RESTORE') {
      setState(() {
        _error = 'Type RESTORE to confirm this destructive action.';
      });
      return;
    }
    setState(() {
      _busy = true;
      _restoring = true;
      _error = null;
    });
    try {
      final repo = ref.read(adminRepositoryProvider);
      final result = await repo.restoreSiteBackup(
        bytes: _pendingBytes,
        filename: _pendingName,
        confirm: 'RESTORE',
      );
      if (!mounted) return;
      setState(() {
        _busy = false;
        _restoring = false;
        _verified = false;
        _pendingBytes = const <int>[];
        _pendingName = '';
        _notice = 'Site backup restored: ${result['tables'] ?? 0} tables';
      });
      await _load();
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _restoring = false;
          _error = e.toString();
        });
      }
    }
  }

  Future<void> _restoreInstance() async {
    if (_selectedInstanceId == null) return;
    final confirmText = _confirm.text.trim();
    if (confirmText != (_selectedInstanceNumber?.toString() ?? '')) {
      setState(() {
        _error =
            'Type the instance number (${_selectedInstanceNumber ?? ''}) to confirm.';
      });
      return;
    }
    setState(() {
      _busy = true;
      _restoring = true;
      _error = null;
    });
    try {
      final repo = ref.read(adminRepositoryProvider);
      final result = await repo.restoreInstanceBackup(
        _selectedInstanceId!,
        bytes: _pendingBytes,
        filename: _pendingName,
        confirm: confirmText,
      );
      if (!mounted) return;
      setState(() {
        _busy = false;
        _restoring = false;
        _verified = false;
        _pendingBytes = const <int>[];
        _pendingName = '';
        _notice =
            'Instance ${_selectedInstanceNumber ?? ''} restored: ${result['tables'] ?? 0} tables';
      });
      await _load();
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _restoring = false;
          _error = e.toString();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppShell(
      title: 'Backup & Restore',
      child: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
          ? Center(
              child: Padding(
                padding: const EdgeInsets.all(AppSpacing.md),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text('Failed to load: $_error'),
                    const SizedBox(height: AppSpacing.md),
                    FilledButton.tonal(
                      onPressed: _load,
                      child: const Text('Retry'),
                    ),
                  ],
                ),
              ),
            )
          : _siteAdmin
          ? _buildSiteSection(context)
          : _buildInstanceSection(context),
    );
  }

  Widget _buildSiteSection(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'Site backups snapshot every instance on this server. Restoring replaces all instances.',
          ),
          const SizedBox(height: AppSpacing.md),
          FilledButton(
            key: const Key('site_run_backup'),
            onPressed: _busy ? null : _runBackup,
            child: Text(_busy ? 'Running…' : 'Run backup now'),
          ),
          if (_notice != null) ...[
            const SizedBox(height: AppSpacing.sm),
            Text(_notice!),
          ],
          const SizedBox(height: AppSpacing.md),
          FilledButton.tonal(
            key: const Key('site_download_now'),
            onPressed: _busy ? null : _downloadNow,
            child: const Text('Download site backup'),
          ),
          const SizedBox(height: AppSpacing.md),
          OutlinedButton(
            key: const Key('site_pick'),
            onPressed: _busy ? null : _pickFile,
            child: const Text('Choose backup file to restore'),
          ),
          const SizedBox(height: AppSpacing.md),
          const Text('Stored backups'),
          if (_files.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: AppSpacing.sm),
              child: Text('No stored backups yet.'),
            )
          else
            ..._files.map(
              (f) => ListTile(
                key: Key('site_file_${f['name']}'),
                title: Text(f['name']?.toString() ?? ''),
                subtitle: Text(
                  '${f['size'] ?? 0} bytes · ${f['modified_at'] ?? ''}',
                ),
                trailing: FilledButton.tonal(
                  key: Key('site_download_${f['name']}'),
                  onPressed: _busy
                      ? null
                      : () => _downloadFile(f['name']?.toString() ?? ''),
                  child: const Text('Download'),
                ),
              ),
            ),
          const SizedBox(height: AppSpacing.md),
          const Text('Restore site backup'),
          OutlinedButton(
            key: const Key('site_verify'),
            onPressed: (_busy || _pendingBytes.isEmpty) ? null : _verify,
            child: const Text('Verify backup file'),
          ),
          if (_verified && _pendingBytes.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.sm),
            TextField(
              key: const Key('site_confirm'),
              controller: _confirm,
              decoration: const InputDecoration(
                labelText: 'Type RESTORE to confirm',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(
              key: const Key('site_restore'),
              onPressed: (_busy || _pendingBytes.isEmpty) ? null : _restoreSite,
              child: Text(_restoring ? 'Restoring…' : 'Restore site backup'),
            ),
          ],
          const SizedBox(height: AppSpacing.md),
          SwitchListTile(
            key: const Key('automation_toggle'),
            title: const Text('Daily site backup'),
            value: _automated,
            onChanged: _busy ? null : (value) => _toggleAutomation(value),
          ),
        ],
      ),
    );
  }

  Widget _buildInstanceSection(BuildContext context) {
    final instances = <Map<String, dynamic>>[
      for (final e in (_overview?['instances'] as List? ?? const []))
        if (e is Map) Map<String, dynamic>.from(e),
    ];
    return SingleChildScrollView(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'Instance backups are manual. Restoring replaces one instance.',
          ),
          const SizedBox(height: AppSpacing.md),
          if (instances.isEmpty)
            const Text('No instances found for this admin.')
          else
            DropdownButtonFormField<String>(
              key: const Key('instance_select'),
              decoration: const InputDecoration(
                labelText: 'Instance',
                border: OutlineInputBorder(),
              ),
              items: [
                for (final i in instances)
                  DropdownMenuItem<String>(
                    value: i['id']?.toString() ?? '',
                    child: Text(
                      '#${i['number'] ?? ''} — ${i['name']?.toString() ?? ''}',
                    ),
                  ),
              ],
              onChanged: (value) {
                setState(() {
                  _selectedInstanceId = value;
                  final match = instances
                      .where((i) => i['id']?.toString() == value)
                      .toList(growable: false);
                  _selectedInstanceNumber = match.isNotEmpty
                      ? int.tryParse(match.first['number']?.toString() ?? '') ??
                            0
                      : null;
                });
              },
            ),
          const SizedBox(height: AppSpacing.md),
          OutlinedButton(
            key: const Key('instance_pick'),
            onPressed: _busy ? null : _pickFile,
            child: const Text('Choose backup file to restore'),
          ),
          const SizedBox(height: AppSpacing.md),
          FilledButton(
            key: const Key('instance_verify'),
            onPressed:
                (_busy || _pendingBytes.isEmpty || _selectedInstanceId == null)
                ? null
                : _verify,
            child: const Text('Verify instance backup'),
          ),
          if (_verified &&
              _pendingBytes.isNotEmpty &&
              _selectedInstanceId != null) ...[
            const SizedBox(height: AppSpacing.sm),
            TextField(
              key: const Key('instance_confirm'),
              controller: _confirm,
              decoration: const InputDecoration(
                labelText: 'Type instance number to confirm',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(
              key: const Key('instance_restore'),
              onPressed:
                  (_busy ||
                      _pendingBytes.isEmpty ||
                      _selectedInstanceId == null)
                  ? null
                  : _restoreInstance,
              child: Text(
                _restoring ? 'Restoring…' : 'Restore instance backup',
              ),
            ),
          ],
        ],
      ),
    );
  }
}
