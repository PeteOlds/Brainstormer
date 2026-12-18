import 'dart:convert';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/theme/tokens.dart';
import '../../core/widgets/app_shell.dart';
import 'ideas_controller.dart';
import '../../core/utils/upload_picker_stub.dart'
    if (dart.library.html) '../../core/utils/upload_picker_web.dart';

/// Create a new idea manually (title + content) or by uploading a
/// markdown/text file.  BUG.034 / BUG.035.
class CreateIdeaPage extends ConsumerStatefulWidget {
  const CreateIdeaPage({super.key});

  @override
  ConsumerState<CreateIdeaPage> createState() => _CreateIdeaPageState();
}

class _CreateIdeaPageState extends ConsumerState<CreateIdeaPage> {
  final _titleCtrl = TextEditingController();
  final _contentCtrl = TextEditingController();
  bool _submitting = false;
  String? _error;

  Future<void> _submit() async {
    final title = _titleCtrl.text.trim();
    final content = _contentCtrl.text.trim();
    if (title.isEmpty || content.isEmpty) {
      setState(() => _error = 'Title and content are required.');
      return;
    }
    setState(() {
      _submitting = true;
      _error = null;
    });
    try {
      await ref.read(ideasRepositoryProvider).create(title, content);
      if (!mounted) return;
      ref.read(ideasControllerProvider.notifier).load(fresh: true);
      // Best-effort duplicate warning: the idea is already saved, so a
      // similarity failure must never block navigation.
      try {
        final matches = await ref
            .read(ideasRepositoryProvider)
            .similarToText('$title\n\n$content');
        if (matches.isNotEmpty && mounted) {
          final first = matches.first;
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text(
                'Similar idea exists: '
                '${(first['reference_code'] ?? '').toString().trim()}: '
                '${(first['prompt_title'] ?? first['title'] ?? '').toString().trim()}',
              ),
            ),
          );
        }
      } catch (_) {
        // Similarity is advisory; ignore failures here.
      }
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        setState(() => _error = e.toString());
      }
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  Future<void> _uploadFile() async {
    List<int>? bytes;
    String? name;
    if (kIsWeb) {
      // file_picker can return null bytes on Flutter web; use the native
      // input so the upload button actually loads the chosen file.
      final picked = await pickTextFile();
      bytes = picked?.bytes;
      name = picked?.name;
    } else {
      final result = await FilePicker.platform.pickFiles(
        type: FileType.custom,
        allowedExtensions: ['md', 'txt'],
        withData: true,
      );
      final file = result == null || result.files.isEmpty
          ? null
          : result.files.first;
      bytes = file?.bytes;
      name = file?.name;
    }
    if (bytes == null) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Could not read that file. Choose a plain .md or .txt file.',
            ),
          ),
        );
      }
      return;
    }
    if (bytes.length > 10 * 1024 * 1024) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('File too large (max 10 MB)')),
        );
      }
      return;
    }
    _contentCtrl.text = utf8.decode(bytes);
    if (_titleCtrl.text.isEmpty && name != null) {
      final base = name.contains('.')
          ? name.substring(0, name.lastIndexOf('.'))
          : name;
      _titleCtrl.text = base;
    }
  }

  @override
  void dispose() {
    _titleCtrl.dispose();
    _contentCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AppShell(
      title: 'New Idea',
      child: _submitting
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(AppSpacing.md),
              children: [
                TextField(
                  controller: _titleCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Title',
                    hintText: 'Enter a title for your idea',
                  ),
                  maxLength: 200,
                ),
                const SizedBox(height: AppSpacing.md),
                TextField(
                  key: const Key('create_idea_content'),
                  controller: _contentCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Content',
                    hintText: 'Describe your idea…',
                    helperText:
                        'Pasted content is kept in full; use upload for very large files.',
                  ),
                  maxLines: 10,
                  // BUG.160: no client-side cap — pasted user stories were
                  // silently cut at 2000 chars. The database column and the
                  // create API accept the full text.
                ),
                const SizedBox(height: AppSpacing.md),
                Row(
                  children: [
                    FilledButton.tonal(
                      onPressed: _uploadFile,
                      child: const Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.upload_file, size: 18),
                          SizedBox(width: 6),
                          Text('Upload .md / .txt'),
                        ],
                      ),
                    ),
                    const SizedBox(width: AppSpacing.md),
                    const Text(
                      'Or paste content above.',
                      style: TextStyle(fontSize: 12, color: Colors.grey),
                    ),
                  ],
                ),
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.only(top: AppSpacing.md),
                    child: Text(
                      _error!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                const SizedBox(height: AppSpacing.md),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    onPressed: _submit,
                    child: const Text('Create Idea'),
                  ),
                ),
              ],
            ),
    );
  }
}
