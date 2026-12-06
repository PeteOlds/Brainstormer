import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/providers.dart';
import '../../core/theme/tokens.dart';

class AcceptInvitePage extends ConsumerStatefulWidget {
  const AcceptInvitePage({super.key, required this.token});

  final String token;

  @override
  ConsumerState<AcceptInvitePage> createState() => _AcceptInvitePageState();
}

class _AcceptInvitePageState extends ConsumerState<AcceptInvitePage> {
  Map<String, dynamic>? _invite;
  bool _loading = true;
  String? _error;
  bool _submitting = false;
  final _name = TextEditingController();
  final _password = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _name.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await ref.read(apiClientProvider).get(
            '/api/v1/invites/${Uri.encodeComponent(widget.token)}',
          );
      if (mounted) setState(() => _invite = data as Map<String, dynamic>);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _accept() async {
    setState(() => _submitting = true);
    try {
      final body = <String, dynamic>{};
      if (_invite?['user_exists'] != true) {
        body['name'] = _name.text.trim();
        body['password'] = _password.text;
      }
      final data = await ref.read(apiClientProvider).post(
            '/api/v1/invites/${Uri.encodeComponent(widget.token)}/accept',
            body: body,
          );
      final raw = data as Map<String, dynamic>;
      final map = (raw['data'] is Map) ? (raw['data'] as Map).cast<String, dynamic>() : raw;
      final access = (map['access_token'] ?? '').toString();
      final refresh = (map['refresh_token'] ?? '').toString();
      final user = (map['user'] as Map?)?.cast<String, dynamic>();
      final instanceId = map['instance_id']?.toString();
      if (access.isNotEmpty) {
        await ref.read(authStoreProvider).saveSession(
              accessToken: access,
              refreshToken: refresh,
              user: user,
              instanceId: instanceId,
            );
        ref.read(currentUserProvider.notifier).state = user;
        if (instanceId != null && instanceId.isNotEmpty) {
          ref.read(currentInstanceProvider.notifier).state = instanceId;
        }
      }
      if (mounted) {
        Navigator.of(context).pushNamedAndRemoveUntil('/dashboard', (_) => false);
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not accept invite: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 520),
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: _loading
                  ? const Center(child: CircularProgressIndicator())
                  : _error != null
                      ? Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text('Invite not available',
                                style: Theme.of(context).textTheme.titleLarge),
                            const SizedBox(height: AppSpacing.sm),
                            Text(_error!, textAlign: TextAlign.center),
                            const SizedBox(height: AppSpacing.md),
                            FilledButton(
                              onPressed: () => Navigator.of(context)
                                  .pushNamedAndRemoveUntil('/login', (_) => false),
                              child: const Text('Go to login'),
                            ),
                          ],
                        )
                      : Column(
                          mainAxisSize: MainAxisSize.min,
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text('Accept invite',
                                style: Theme.of(context).textTheme.headlineSmall),
                            const SizedBox(height: AppSpacing.sm),
                            Text(
                              'You have been invited to join ${_invite?['instance_name'] ?? 'an instance'} as ${_invite?['role'] ?? 'a member'}.',
                            ),
                            const SizedBox(height: AppSpacing.sm),
                            Text('Email: ${_invite?['email'] ?? ''}'),
                            const SizedBox(height: AppSpacing.lg),
                            if (_invite?['user_exists'] != true) ...[
                              TextField(
                                controller: _name,
                                key: const Key('invite_accept_name'),
                                decoration: const InputDecoration(labelText: 'Name'),
                              ),
                              const SizedBox(height: AppSpacing.sm),
                              TextField(
                                controller: _password,
                                key: const Key('invite_accept_password'),
                                decoration:
                                    const InputDecoration(labelText: 'Password (min 8 chars)'),
                                obscureText: true,
                              ),
                              const SizedBox(height: AppSpacing.md),
                            ] else ...[
                              const Text(
                                'An account already exists for this email. Accepting will add it to the instance.',
                              ),
                              const SizedBox(height: AppSpacing.md),
                            ],
                            FilledButton(
                              key: const Key('invite_accept_submit'),
                              onPressed: _submitting ? null : _accept,
                              child: Text(_submitting ? 'Accepting...' : 'Accept invite'),
                            ),
                          ],
                        ),
            ),
          ),
        ),
      ),
    );
  }
}
