// GENERATED CODE - DO NOT MODIFY BY HAND

part of 'idea_models.dart';

// **************************************************************************
// JsonSerializableGenerator
// **************************************************************************

_$IdeaSummaryImpl _$$IdeaSummaryImplFromJson(Map<String, dynamic> json) =>
    _$IdeaSummaryImpl(
      id: json['id'] as String,
      referenceCode: json['referenceCode'] as String,
      promptTitle: json['promptTitle'] as String,
      summary: json['summary'] as String?,
      content: json['content'] as String?,
      status: json['status'] as String,
      promptConfigId: json['promptConfigId'] as String?,
      createdById: json['createdById'] as String?,
      instanceId: json['instanceId'] as String?,
      parentId: json['parentId'] as String?,
      parentReferenceCode: json['parentReferenceCode'] as String?,
      parentTitle: json['parentTitle'] as String?,
      childKind: json['childKind'] as String?,
      contentEditedAt: json['contentEditedAt'] as String?,
      commentCount: (json['commentCount'] as num?)?.toInt() ?? 0,
      upvotes: (json['upvotes'] as num?)?.toInt() ?? 0,
      downvotes: (json['downvotes'] as num?)?.toInt() ?? 0,
      netScore: (json['netScore'] as num?)?.toInt() ?? 0,
      userVote: (json['userVote'] as num?)?.toInt(),
      createdAt: json['createdAt'] as String?,
      actionsRun:
          (json['actionsRun'] as List<dynamic>?)
              ?.map((e) => e as String)
              .toList() ??
          const [],
      analysisCount: (json['analysisCount'] as num?)?.toInt() ?? 0,
      pendingRuns: (json['pendingRuns'] as num?)?.toInt() ?? 0,
      structuredContent:
          json['structuredContent'] as Map<String, dynamic>? ??
          const <String, dynamic>{},
    );

Map<String, dynamic> _$$IdeaSummaryImplToJson(_$IdeaSummaryImpl instance) =>
    <String, dynamic>{
      'id': instance.id,
      'referenceCode': instance.referenceCode,
      'promptTitle': instance.promptTitle,
      'summary': instance.summary,
      'content': instance.content,
      'status': instance.status,
      'promptConfigId': instance.promptConfigId,
      'createdById': instance.createdById,
      'instanceId': instance.instanceId,
      'parentId': instance.parentId,
      'parentReferenceCode': instance.parentReferenceCode,
      'parentTitle': instance.parentTitle,
      'childKind': instance.childKind,
      'contentEditedAt': instance.contentEditedAt,
      'commentCount': instance.commentCount,
      'upvotes': instance.upvotes,
      'downvotes': instance.downvotes,
      'netScore': instance.netScore,
      'userVote': instance.userVote,
      'createdAt': instance.createdAt,
      'actionsRun': instance.actionsRun,
      'analysisCount': instance.analysisCount,
      'pendingRuns': instance.pendingRuns,
      'structuredContent': instance.structuredContent,
    };

_$ActionFailureImpl _$$ActionFailureImplFromJson(Map<String, dynamic> json) =>
    _$ActionFailureImpl(
      actionType: json['actionType'] as String,
      error: json['error'] as String,
      provider: json['provider'] as String?,
      model: json['model'] as String?,
      finishedAt: json['finishedAt'] as String?,
      hasCurrentResult: json['hasCurrentResult'] as bool? ?? false,
      currentVersion: (json['currentVersion'] as num?)?.toInt(),
      currentVerified: json['currentVerified'] as bool? ?? false,
    );

Map<String, dynamic> _$$ActionFailureImplToJson(_$ActionFailureImpl instance) =>
    <String, dynamic>{
      'actionType': instance.actionType,
      'error': instance.error,
      'provider': instance.provider,
      'model': instance.model,
      'finishedAt': instance.finishedAt,
      'hasCurrentResult': instance.hasCurrentResult,
      'currentVersion': instance.currentVersion,
      'currentVerified': instance.currentVerified,
    };

_$ActionResultImpl _$$ActionResultImplFromJson(Map<String, dynamic> json) =>
    _$ActionResultImpl(
      id: json['id'] as String,
      actionType: json['actionType'] as String,
      version: (json['version'] as num?)?.toInt() ?? 1,
      isCurrent: json['isCurrent'] as bool? ?? true,
      targetId: json['targetId'] as String?,
      output: json['output'] as Map<String, dynamic>?,
      providerUsed: json['providerUsed'] as String?,
      modelUsed: json['modelUsed'] as String?,
      stale: json['stale'] as bool? ?? false,
      staleReason: json['staleReason'] as String?,
    );

Map<String, dynamic> _$$ActionResultImplToJson(_$ActionResultImpl instance) =>
    <String, dynamic>{
      'id': instance.id,
      'actionType': instance.actionType,
      'version': instance.version,
      'isCurrent': instance.isCurrent,
      'targetId': instance.targetId,
      'output': instance.output,
      'providerUsed': instance.providerUsed,
      'modelUsed': instance.modelUsed,
      'stale': instance.stale,
      'staleReason': instance.staleReason,
    };

_$IdeaCommentImpl _$$IdeaCommentImplFromJson(Map<String, dynamic> json) =>
    _$IdeaCommentImpl(
      id: json['id'] as String,
      body: json['body'] as String,
      author: json['author'] as String?,
      parentId: json['parentId'] as String?,
      phase: json['phase'] as String?,
      isIgnored: json['isIgnored'] as bool?,
      createdAt: json['createdAt'] as String?,
      replies:
          (json['replies'] as List<dynamic>?)
              ?.map((e) => IdeaComment.fromJson(e as Map<String, dynamic>))
              .toList() ??
          const [],
      userVote: (json['userVote'] as num?)?.toInt(),
      upvotes: (json['upvotes'] as num?)?.toInt() ?? 0,
      downvotes: (json['downvotes'] as num?)?.toInt() ?? 0,
      netScore: (json['netScore'] as num?)?.toInt() ?? 0,
    );

Map<String, dynamic> _$$IdeaCommentImplToJson(_$IdeaCommentImpl instance) =>
    <String, dynamic>{
      'id': instance.id,
      'body': instance.body,
      'author': instance.author,
      'parentId': instance.parentId,
      'phase': instance.phase,
      'isIgnored': instance.isIgnored,
      'createdAt': instance.createdAt,
      'replies': instance.replies,
      'userVote': instance.userVote,
      'upvotes': instance.upvotes,
      'downvotes': instance.downvotes,
      'netScore': instance.netScore,
    };
