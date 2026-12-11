import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/providers.dart';
import '../../core/theme/tokens.dart';
import '../../core/utils/upload_picker_stub.dart'
    if (dart.library.html) '../../core/utils/upload_picker_web.dart';
import '../../core/widgets/app_shell.dart';

class ProfilePage extends ConsumerStatefulWidget {
  const ProfilePage({super.key});

  @override
  ConsumerState<ProfilePage> createState() => _ProfilePageState();
}

class _ProfilePageState extends ConsumerState<ProfilePage> {
  late final TextEditingController _name;
  late final TextEditingController _email;
  String? _error;
  String? _avatarUrl;

  @override
  void initState() {
    super.initState();
    final user = ref.read(currentUserProvider) ?? const <String, dynamic>{};
    _name = TextEditingController(text: user['name']?.toString() ?? '');
    _email = TextEditingController(text: user['email']?.toString() ?? '');
    _avatarUrl = user['avatar_url']?.toString();
  }

  @override
  void dispose() {
    _name.dispose();
    _email.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _error = null);
    try {
      final data = await ref.read(apiClientProvider).patch(
            '/api/v1/me/settings',
            body: {'name': _name.text.trim(), 'email': _email.text.trim()},
          ) as Map<String, dynamic>;
      final envelope = (data['data'] as Map?) ?? data;
      final user = Map<String, dynamic>.from((envelope['user'] as Map?) ?? {});
      final store = ref.read(authStoreProvider);
      await store.saveSession(
        accessToken: (await store.readAccessToken()) ?? '',
        refreshToken: (await store.readRefreshToken()) ?? '',
        user: user,
        instanceId: await store.readInstanceId(),
      );
      if (!mounted) return;
      ref.read(currentUserProvider.notifier).state = user;
      setState(() => _avatarUrl = user['avatar_url']?.toString());
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Profile updated.')),
      );
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _uploadAvatar() async {
    // Native browser input on web (BUG.104); picker errors surface.
    PickedUpload? file;
    try {
      if (kIsWeb) {
        file = await pickUploadFile(
          accept: acceptForExtensions(['png', 'jpg', 'jpeg', 'webp']),
        );
      } else {
        final result = await FilePicker.platform.pickFiles(
          type: FileType.custom,
          allowedExtensions: ['png', 'jpg', 'jpeg', 'webp'],
          withData: true,
        );
        final picked = result == null || result.files.isEmpty
            ? null
            : result.files.first;
        if (picked != null && picked.bytes != null) {
          file = PickedUpload(picked.name, picked.bytes!);
        }
      }
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
      return;
    }
    if (file == null) return;
    try {
      final data = await ref.read(apiClientProvider).postMultipart(
            '/api/v1/me/avatar',
            bytes: file.bytes,
            filename: file.name,
          ) as Map<String, dynamic>;
      final envelope = (data['data'] as Map?) ?? data;
      final user = Map<String, dynamic>.from((envelope['user'] as Map?) ?? {});
      final store = ref.read(authStoreProvider);
      await store.saveSession(
        accessToken: (await store.readAccessToken()) ?? '',
        refreshToken: (await store.readRefreshToken()) ?? '',
        user: user,
        instanceId: await store.readInstanceId(),
      );
      if (!mounted) return;
      ref.read(currentUserProvider.notifier).state = user;
      setState(() => _avatarUrl = user['avatar_url']?.toString());
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppShell(
      title: 'Profile',
      child: ListView(
        padding: const EdgeInsets.all(AppSpacing.md),
        children: [
          CircleAvatar(
            radius: 36,
            backgroundImage: (_avatarUrl ?? '').isNotEmpty
                ? NetworkImage(_avatarUrl!)
                : null,
            child: (_avatarUrl ?? '').isEmpty ? const Icon(Icons.person) : null,
          ),
          const SizedBox(height: AppSpacing.sm),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton.tonalIcon(
              icon: const Icon(Icons.upload, size: 18),
              label: const Text('Upload avatar'),
              onPressed: _uploadAvatar,
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          TextField(
            key: const Key('profile_name'),
            controller: _name,
            decoration: const InputDecoration(labelText: 'Name'),
          ),
          const SizedBox(height: AppSpacing.sm),
          TextField(
            key: const Key('profile_email'),
            controller: _email,
            decoration: const InputDecoration(labelText: 'Email'),
            keyboardType: TextInputType.emailAddress,
          ),
          if (_error != null) ...[
            const SizedBox(height: AppSpacing.sm),
            Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
          const SizedBox(height: AppSpacing.md),
          FilledButton(
            key: const Key('profile_save'),
            onPressed: _save,
            child: const Text('Save'),
          ),
        ],
      ),
    );
  }
}
