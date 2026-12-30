import '../../core/network/api_client.dart';
import 'idea_models.dart';

/// Ideas API surface. Paginated lists, detail, votes, comments, status,
/// secondary actions and chat — all through the shared ApiClient.
class IdeasRepository {
  IdeasRepository({required this.api});

  final ApiClient api;

  Future<List<Map<String, dynamic>>> documents(String id) async {
    final data = await api.get('/api/v1/ideas/$id/documents');
    final list = (data as Map<String, dynamic>)['documents'] as List? ?? [];
    return [for (final e in list) Map<String, dynamic>.from(e as Map)];
  }

  Future<Map<String, dynamic>> document(String id, String kind) async {
    final data = await api.get('/api/v1/ideas/$id/documents/$kind');
    return Map<String, dynamic>.from(
      (data as Map<String, dynamic>)['document'] as Map,
    );
  }

  Future<int> saveDocument(String id, String kind, String markdown) async {
    final data = await api.put(
      '/api/v1/ideas/$id/documents/$kind',
      body: {
        'content': {'markdown': markdown},
      },
    );
    return (data as Map<String, dynamic>)['version'] as int;
  }

  Future<String> exportDocument(String id, String kind) async {
    final data = await api.get('/api/v1/ideas/$id/documents/$kind/export');
    return (data as Map<String, dynamic>)['markdown']?.toString() ?? '';
  }

  /// Meaning-based hits across ideas, Briefs, Designs and builds.
  Future<List<Map<String, dynamic>>> semanticSearch(String query) async {
    final data = await api.post(
      '/api/v1/search/semantic',
      body: {'query': query},
    );
    final list = (data as Map<String, dynamic>)['hits'] as List? ?? [];
    return [
      for (final e in list)
        if (e is Map) Map<String, dynamic>.from(e),
    ];
  }

  Future<Map<String, dynamic>> list({
    int page = 1,
    int limit = 20,
    String status = 'ACTIVE_ONLY',
    String sortBy = 'created_at',
    String? search,
    String? promptConfigId,
    String? model,
    bool fresh = false,
  }) async {
    final trimmedSearch = (search ?? '').trim();
    final query = <String, String>{
      'page': '$page',
      'limit': '$limit',
      'status': status,
      'sort_by': sortBy,
    };
    if (trimmedSearch.isNotEmpty) query['search'] = trimmedSearch;
    final prompt = promptConfigId;
    if (prompt != null) query['prompt_config_id'] = prompt;
    final modelName = model;
    if (modelName != null) query['model'] = modelName;
    final data = await api.get(
      '/api/v1/ideas',
      query: query,
      cacheFor: fresh ? null : const Duration(seconds: 60),
    );
    final map = data as Map<String, dynamic>;
    return {
      'ideas': [
        for (final e in (map['ideas'] as List? ?? []))
          IdeaSummary.fromJson(e as Map<String, dynamic>),
      ],
      'total': map['total'] ?? 0,
      'pages': map['pages'] ?? 1,
    };
  }

  /// Ideas similar to free text, used as a duplicate warning at creation.
  Future<List<Map<String, dynamic>>> similarToText(String text) async {
    final data = await api.post('/api/v1/ideas/similar', body: {'text': text});
    final list = (data as Map<String, dynamic>)['ideas'] as List? ?? [];
    return [
      for (final e in list)
        if (e is Map) Map<String, dynamic>.from(e),
    ];
  }

  /// Existing similar ideas for a stored idea, plus a retry for its embedding.
  Future<List<Map<String, dynamic>>> similar(String id) async {
    final data = await api.post('/api/v1/ideas/$id/similar');
    final list = (data as Map<String, dynamic>)['ideas'] as List? ?? [];
    return [
      for (final e in list)
        if (e is Map) Map<String, dynamic>.from(e),
    ];
  }

  /// One guided-refine turn (REQ.124): starts/continues the one-question
  /// conversation, or finalizes it into a snapshot on stop. Returns the
  /// response data: `{session_id, reply, snapshot, finalized}` where
  /// `snapshot` is null until the session is finalized.
  Future<Map<String, dynamic>> guidedRefine(
    String id, {
    String message = '',
    bool start = false,
    bool finalize = false,
  }) async {
    final data = await api.post(
      '/api/v1/ideas/$id/refine',
      body: {
        if (message.isNotEmpty) 'message': message,
        if (start) 'start': true,
        if (finalize) 'finalize': true,
      },
    );
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  /// Apply structured-field updates to an idea (REQ.132): merges into
  /// the idea's structured content via the audited PATCH endpoint.
  /// Owner/instance-admin only (backend enforces, 403 surfaces).
  Future<void> applyStructuredFields(
    String id,
    Map<String, dynamic> fields,
  ) async {
    await api.patch('/api/v1/ideas/$id', body: {'structured_content': fields});
  }

  Future<Map<String, dynamic>> buildVersionDiff(
    String id,
    int fromVersion,
    int toVersion,
  ) async {
    final data = await api.get(
      '/api/v1/ideas/$id/build-versions/diff',
      query: {'from': '$fromVersion', 'to': '$toVersion'},
    );
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> promoteBuildVersion(
    String id,
    int version,
  ) async {
    final data = await api.post(
      '/api/v1/ideas/$id/build-versions/$version/promote',
    );
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  /// Boot/smoke result for the currently written build version.
  Future<void> reverifyBuild(String id) async {
    await api.post('/api/v1/ideas/$id/build-verification/verify');
  }

  /// REQ.139: queue a BUILD_CODE repair from failed generated-app tests.
  Future<Map<String, dynamic>> repairFailingTests(String id) async {
    final data = await api.post(
      '/api/v1/ideas/$id/tests/repair',
      invalidatePrefix: '/api/v1/ideas',
    );
    return data as Map<String, dynamic>;
  }

  Future<void> applyBuildFix(String id) async {
    await api.post('/api/v1/ideas/$id/build-verification/fix');
  }

  /// REQ.152: restore the last verified local git checkpoint.
  Future<Map<String, dynamic>> rollbackBuild(String id) async {
    final data = await api.post('/api/v1/ideas/$id/build-rollback');
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> buildVerification(String id) async {
    final data = await api.get('/api/v1/ideas/$id/build-verification');
    return Map<String, dynamic>.from(data as Map<String, dynamic>);
  }

  Future<void> reembed(String id) async {
    await api.post('/api/v1/ideas/$id/embed');
  }

  Future<IdeaDetail> detail(String id) async {
    final data = await api.get('/api/v1/ideas/$id');
    return IdeaDetail.fromJson(data as Map<String, dynamic>);
  }

  Future<bool> isBookmarked(String ideaId) async {
    final data = await api.get('/api/v1/bookmarks');
    final items =
        (data as Map<String, dynamic>)['bookmarks'] as List? ?? const [];
    return items.any((e) => e is Map && e['idea_id']?.toString() == ideaId);
  }

  Future<void> bookmarkIdea(String ideaId) async {
    await api.post('/api/v1/bookmarks', body: {'idea_id': ideaId});
  }

  Future<void> unbookmarkIdea(String ideaId) async {
    await api.delete('/api/v1/bookmarks/$ideaId');
  }

  /// Secondary actions available for this idea at its current stage, plus
  /// the results already produced for it.
  Future<Map<String, dynamic>> availableActions(String id) async {
    final data = await api.get('/api/v1/ideas/$id/actions');
    return data as Map<String, dynamic>;
  }

  Future<VoteResult> vote(String id, int direction) async {
    final data = await api.post(
      '/api/v1/ideas/$id/vote',
      body: {'direction': direction},
      invalidatePrefix: '/api/v1/ideas',
    );
    return VoteResult.fromJson(data as Map<String, dynamic>);
  }

  /// Upvote or downvote a comment on an idea (toggle server-side).
  Future<VoteResult> voteComment(
    String ideaId,
    String commentId,
    int direction,
  ) async {
    final data = await api.post(
      '/api/v1/ideas/$ideaId/comments/$commentId/vote',
      body: {'direction': direction},
      invalidatePrefix: '/api/v1/ideas',
    );
    return VoteResult.fromJson(data as Map<String, dynamic>);
  }

  Future<IdeaSummary> create(String title, String content) async {
    final data =
        await api.post(
              '/api/v1/ideas',
              body: {'prompt_title': title, 'raw_content': content},
              invalidatePrefix: '/api/v1/ideas',
            )
            as Map<String, dynamic>;
    return IdeaSummary.fromJson(data);
  }

  Future<IdeaSummary> updateContent(
    String id,
    Map<String, dynamic> fields,
  ) async {
    final data = await api.patch(
      '/api/v1/ideas/$id',
      body: fields,
      invalidatePrefix: '/api/v1/ideas',
    );
    final map = data as Map<String, dynamic>;
    final ideaJson = map.containsKey('idea')
        ? map['idea'] as Map<String, dynamic>
        : map;
    return IdeaSummary.fromJson(ideaJson);
  }

  Future<IdeaSummary> changeStatus(String id, String status) async {
    final data = await api.patch(
      '/api/v1/ideas/$id/status',
      body: {'status': status},
      invalidatePrefix: '/api/v1/ideas',
    );
    // Status endpoint returns the bare idea (with user_vote); wrap leniently.
    final map = data as Map<String, dynamic>;
    final ideaJson = map.containsKey('idea')
        ? map['idea'] as Map<String, dynamic>
        : map;
    return IdeaSummary.fromJson(ideaJson);
  }

  /// Bulk move (admin only server-side). Returns moved/skipped counts.
  Future<Map<String, dynamic>> bulkStatus(
    List<String> ideaIds,
    String status,
  ) async {
    final data = await api.patch(
      '/api/v1/ideas/bulk-status',
      body: {'idea_ids': ideaIds, 'status': status},
      invalidatePrefix: '/api/v1/ideas',
    );
    return data as Map<String, dynamic>;
  }

  Future<List<IdeaComment>> comments(String id, {String? phase}) async {
    final data = await api.get(
      '/api/v1/ideas/$id/comments',
      query: phase == null ? null : {'phase': phase},
    );
    final list = ((data as Map<String, dynamic>)['comments'] as List? ?? []);
    return [
      for (final e in list)
        IdeaComment.fromJson(
          (e as Map).map((k, v) => MapEntry(k.toString(), v)),
        ),
    ];
  }

  Future<IdeaComment> postComment(
    String id,
    String body, {
    String? parentId,
  }) async {
    final payload = <String, dynamic>{'body': body};
    final parent = parentId;
    if (parent != null) payload['parent_id'] = parent;
    final data = await api.post('/api/v1/ideas/$id/comments', body: payload);
    final map = data as Map<String, dynamic>;
    final commentJson = (map['comment'] as Map?) ?? map;
    return IdeaComment.fromJson(
      commentJson.map((k, v) => MapEntry(k.toString(), v)),
    );
  }

  Future<Map<String, dynamic>> runAction(
    String id,
    String actionType, {
    bool confirm = false,
    String? providerOverride,
    String? modelOverride,
  }) async {
    final body = <String, dynamic>{
      'action_type': actionType,
      'confirm': confirm,
    };
    // REQ.134: optional per-run provider/model choice (any configured
    // provider); omitted means the instance's model role chain applies.
    if (providerOverride != null && providerOverride.isNotEmpty) {
      body['provider_override'] = providerOverride;
    }
    if (modelOverride != null && modelOverride.isNotEmpty) {
      body['model_override'] = modelOverride;
    }
    final data = await api.post(
      '/api/v1/ideas/$id/actions',
      body: body,
      // A queued action changes the idea's run history; drop cached lists.
      invalidatePrefix: '/api/v1/ideas',
    );
    return data as Map<String, dynamic>;
  }

  Future<List<Map<String, dynamic>>> actions() async {
    final data = await api.get('/api/v1/actions');
    return [
      for (final e
          in ((data as Map<String, dynamic>)['actions'] as List? ?? []))
        (e as Map).map((k, v) => MapEntry(k.toString(), v)),
    ];
  }
}
