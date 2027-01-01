// coverage:ignore-file
// GENERATED CODE - DO NOT MODIFY BY HAND
// ignore_for_file: type=lint
// ignore_for_file: unused_element, deprecated_member_use, deprecated_member_use_from_same_package, use_function_type_syntax_for_parameters, unnecessary_const, avoid_init_to_null, invalid_override_different_default_values_named, prefer_expression_function_bodies, annotate_overrides, invalid_annotation_target, unnecessary_question_mark

part of 'idea_models.dart';

// **************************************************************************
// FreezedGenerator
// **************************************************************************

T _$identity<T>(T value) => value;

final _privateConstructorUsedError = UnsupportedError(
  'It seems like you constructed your class using `MyClass._()`. This constructor is only meant to be used by freezed and you are not supposed to need it nor use it.\nPlease check the documentation here for more information: https://github.com/rrousselGit/freezed#adding-getters-and-methods-to-our-models',
);

IdeaSummary _$IdeaSummaryFromJson(Map<String, dynamic> json) {
  return _IdeaSummary.fromJson(json);
}

/// @nodoc
mixin _$IdeaSummary {
  String get id => throw _privateConstructorUsedError;
  String get referenceCode => throw _privateConstructorUsedError;
  String get promptTitle => throw _privateConstructorUsedError;
  String? get summary =>
      throw _privateConstructorUsedError; // BUG.162: full raw content from the detail payload (list payloads
  // only carry the excerpt).
  String? get content => throw _privateConstructorUsedError;
  String get status => throw _privateConstructorUsedError;
  String? get promptConfigId => throw _privateConstructorUsedError;
  String? get createdById => throw _privateConstructorUsedError;
  String? get instanceId => throw _privateConstructorUsedError;
  String? get parentId =>
      throw _privateConstructorUsedError; // BUG.186: parent association is already returned by Idea.to_dict().
  String? get parentReferenceCode => throw _privateConstructorUsedError;
  String? get parentTitle => throw _privateConstructorUsedError;
  String? get childKind =>
      throw _privateConstructorUsedError; // REQ.138: last content-affecting IdeaEdit timestamp.
  String? get contentEditedAt => throw _privateConstructorUsedError;
  int get commentCount => throw _privateConstructorUsedError;
  int get upvotes => throw _privateConstructorUsedError;
  int get downvotes => throw _privateConstructorUsedError;
  int get netScore => throw _privateConstructorUsedError;
  int? get userVote => throw _privateConstructorUsedError;
  String? get createdAt => throw _privateConstructorUsedError;
  List<String> get actionsRun => throw _privateConstructorUsedError;
  int get analysisCount => throw _privateConstructorUsedError;
  int get pendingRuns =>
      throw _privateConstructorUsedError; // REQ.132: current structured fields (detail payload only; list
  // payloads without content default to empty).
  Map<String, dynamic> get structuredContent =>
      throw _privateConstructorUsedError;

  /// Serializes this IdeaSummary to a JSON map.
  Map<String, dynamic> toJson() => throw _privateConstructorUsedError;

  /// Create a copy of IdeaSummary
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  $IdeaSummaryCopyWith<IdeaSummary> get copyWith =>
      throw _privateConstructorUsedError;
}

/// @nodoc
abstract class $IdeaSummaryCopyWith<$Res> {
  factory $IdeaSummaryCopyWith(
    IdeaSummary value,
    $Res Function(IdeaSummary) then,
  ) = _$IdeaSummaryCopyWithImpl<$Res, IdeaSummary>;
  @useResult
  $Res call({
    String id,
    String referenceCode,
    String promptTitle,
    String? summary,
    String? content,
    String status,
    String? promptConfigId,
    String? createdById,
    String? instanceId,
    String? parentId,
    String? parentReferenceCode,
    String? parentTitle,
    String? childKind,
    String? contentEditedAt,
    int commentCount,
    int upvotes,
    int downvotes,
    int netScore,
    int? userVote,
    String? createdAt,
    List<String> actionsRun,
    int analysisCount,
    int pendingRuns,
    Map<String, dynamic> structuredContent,
  });
}

/// @nodoc
class _$IdeaSummaryCopyWithImpl<$Res, $Val extends IdeaSummary>
    implements $IdeaSummaryCopyWith<$Res> {
  _$IdeaSummaryCopyWithImpl(this._value, this._then);

  // ignore: unused_field
  final $Val _value;
  // ignore: unused_field
  final $Res Function($Val) _then;

  /// Create a copy of IdeaSummary
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? id = null,
    Object? referenceCode = null,
    Object? promptTitle = null,
    Object? summary = freezed,
    Object? content = freezed,
    Object? status = null,
    Object? promptConfigId = freezed,
    Object? createdById = freezed,
    Object? instanceId = freezed,
    Object? parentId = freezed,
    Object? parentReferenceCode = freezed,
    Object? parentTitle = freezed,
    Object? childKind = freezed,
    Object? contentEditedAt = freezed,
    Object? commentCount = null,
    Object? upvotes = null,
    Object? downvotes = null,
    Object? netScore = null,
    Object? userVote = freezed,
    Object? createdAt = freezed,
    Object? actionsRun = null,
    Object? analysisCount = null,
    Object? pendingRuns = null,
    Object? structuredContent = null,
  }) {
    return _then(
      _value.copyWith(
            id: null == id
                ? _value.id
                : id // ignore: cast_nullable_to_non_nullable
                      as String,
            referenceCode: null == referenceCode
                ? _value.referenceCode
                : referenceCode // ignore: cast_nullable_to_non_nullable
                      as String,
            promptTitle: null == promptTitle
                ? _value.promptTitle
                : promptTitle // ignore: cast_nullable_to_non_nullable
                      as String,
            summary: freezed == summary
                ? _value.summary
                : summary // ignore: cast_nullable_to_non_nullable
                      as String?,
            content: freezed == content
                ? _value.content
                : content // ignore: cast_nullable_to_non_nullable
                      as String?,
            status: null == status
                ? _value.status
                : status // ignore: cast_nullable_to_non_nullable
                      as String,
            promptConfigId: freezed == promptConfigId
                ? _value.promptConfigId
                : promptConfigId // ignore: cast_nullable_to_non_nullable
                      as String?,
            createdById: freezed == createdById
                ? _value.createdById
                : createdById // ignore: cast_nullable_to_non_nullable
                      as String?,
            instanceId: freezed == instanceId
                ? _value.instanceId
                : instanceId // ignore: cast_nullable_to_non_nullable
                      as String?,
            parentId: freezed == parentId
                ? _value.parentId
                : parentId // ignore: cast_nullable_to_non_nullable
                      as String?,
            parentReferenceCode: freezed == parentReferenceCode
                ? _value.parentReferenceCode
                : parentReferenceCode // ignore: cast_nullable_to_non_nullable
                      as String?,
            parentTitle: freezed == parentTitle
                ? _value.parentTitle
                : parentTitle // ignore: cast_nullable_to_non_nullable
                      as String?,
            childKind: freezed == childKind
                ? _value.childKind
                : childKind // ignore: cast_nullable_to_non_nullable
                      as String?,
            contentEditedAt: freezed == contentEditedAt
                ? _value.contentEditedAt
                : contentEditedAt // ignore: cast_nullable_to_non_nullable
                      as String?,
            commentCount: null == commentCount
                ? _value.commentCount
                : commentCount // ignore: cast_nullable_to_non_nullable
                      as int,
            upvotes: null == upvotes
                ? _value.upvotes
                : upvotes // ignore: cast_nullable_to_non_nullable
                      as int,
            downvotes: null == downvotes
                ? _value.downvotes
                : downvotes // ignore: cast_nullable_to_non_nullable
                      as int,
            netScore: null == netScore
                ? _value.netScore
                : netScore // ignore: cast_nullable_to_non_nullable
                      as int,
            userVote: freezed == userVote
                ? _value.userVote
                : userVote // ignore: cast_nullable_to_non_nullable
                      as int?,
            createdAt: freezed == createdAt
                ? _value.createdAt
                : createdAt // ignore: cast_nullable_to_non_nullable
                      as String?,
            actionsRun: null == actionsRun
                ? _value.actionsRun
                : actionsRun // ignore: cast_nullable_to_non_nullable
                      as List<String>,
            analysisCount: null == analysisCount
                ? _value.analysisCount
                : analysisCount // ignore: cast_nullable_to_non_nullable
                      as int,
            pendingRuns: null == pendingRuns
                ? _value.pendingRuns
                : pendingRuns // ignore: cast_nullable_to_non_nullable
                      as int,
            structuredContent: null == structuredContent
                ? _value.structuredContent
                : structuredContent // ignore: cast_nullable_to_non_nullable
                      as Map<String, dynamic>,
          )
          as $Val,
    );
  }
}

/// @nodoc
abstract class _$$IdeaSummaryImplCopyWith<$Res>
    implements $IdeaSummaryCopyWith<$Res> {
  factory _$$IdeaSummaryImplCopyWith(
    _$IdeaSummaryImpl value,
    $Res Function(_$IdeaSummaryImpl) then,
  ) = __$$IdeaSummaryImplCopyWithImpl<$Res>;
  @override
  @useResult
  $Res call({
    String id,
    String referenceCode,
    String promptTitle,
    String? summary,
    String? content,
    String status,
    String? promptConfigId,
    String? createdById,
    String? instanceId,
    String? parentId,
    String? parentReferenceCode,
    String? parentTitle,
    String? childKind,
    String? contentEditedAt,
    int commentCount,
    int upvotes,
    int downvotes,
    int netScore,
    int? userVote,
    String? createdAt,
    List<String> actionsRun,
    int analysisCount,
    int pendingRuns,
    Map<String, dynamic> structuredContent,
  });
}

/// @nodoc
class __$$IdeaSummaryImplCopyWithImpl<$Res>
    extends _$IdeaSummaryCopyWithImpl<$Res, _$IdeaSummaryImpl>
    implements _$$IdeaSummaryImplCopyWith<$Res> {
  __$$IdeaSummaryImplCopyWithImpl(
    _$IdeaSummaryImpl _value,
    $Res Function(_$IdeaSummaryImpl) _then,
  ) : super(_value, _then);

  /// Create a copy of IdeaSummary
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? id = null,
    Object? referenceCode = null,
    Object? promptTitle = null,
    Object? summary = freezed,
    Object? content = freezed,
    Object? status = null,
    Object? promptConfigId = freezed,
    Object? createdById = freezed,
    Object? instanceId = freezed,
    Object? parentId = freezed,
    Object? parentReferenceCode = freezed,
    Object? parentTitle = freezed,
    Object? childKind = freezed,
    Object? contentEditedAt = freezed,
    Object? commentCount = null,
    Object? upvotes = null,
    Object? downvotes = null,
    Object? netScore = null,
    Object? userVote = freezed,
    Object? createdAt = freezed,
    Object? actionsRun = null,
    Object? analysisCount = null,
    Object? pendingRuns = null,
    Object? structuredContent = null,
  }) {
    return _then(
      _$IdeaSummaryImpl(
        id: null == id
            ? _value.id
            : id // ignore: cast_nullable_to_non_nullable
                  as String,
        referenceCode: null == referenceCode
            ? _value.referenceCode
            : referenceCode // ignore: cast_nullable_to_non_nullable
                  as String,
        promptTitle: null == promptTitle
            ? _value.promptTitle
            : promptTitle // ignore: cast_nullable_to_non_nullable
                  as String,
        summary: freezed == summary
            ? _value.summary
            : summary // ignore: cast_nullable_to_non_nullable
                  as String?,
        content: freezed == content
            ? _value.content
            : content // ignore: cast_nullable_to_non_nullable
                  as String?,
        status: null == status
            ? _value.status
            : status // ignore: cast_nullable_to_non_nullable
                  as String,
        promptConfigId: freezed == promptConfigId
            ? _value.promptConfigId
            : promptConfigId // ignore: cast_nullable_to_non_nullable
                  as String?,
        createdById: freezed == createdById
            ? _value.createdById
            : createdById // ignore: cast_nullable_to_non_nullable
                  as String?,
        instanceId: freezed == instanceId
            ? _value.instanceId
            : instanceId // ignore: cast_nullable_to_non_nullable
                  as String?,
        parentId: freezed == parentId
            ? _value.parentId
            : parentId // ignore: cast_nullable_to_non_nullable
                  as String?,
        parentReferenceCode: freezed == parentReferenceCode
            ? _value.parentReferenceCode
            : parentReferenceCode // ignore: cast_nullable_to_non_nullable
                  as String?,
        parentTitle: freezed == parentTitle
            ? _value.parentTitle
            : parentTitle // ignore: cast_nullable_to_non_nullable
                  as String?,
        childKind: freezed == childKind
            ? _value.childKind
            : childKind // ignore: cast_nullable_to_non_nullable
                  as String?,
        contentEditedAt: freezed == contentEditedAt
            ? _value.contentEditedAt
            : contentEditedAt // ignore: cast_nullable_to_non_nullable
                  as String?,
        commentCount: null == commentCount
            ? _value.commentCount
            : commentCount // ignore: cast_nullable_to_non_nullable
                  as int,
        upvotes: null == upvotes
            ? _value.upvotes
            : upvotes // ignore: cast_nullable_to_non_nullable
                  as int,
        downvotes: null == downvotes
            ? _value.downvotes
            : downvotes // ignore: cast_nullable_to_non_nullable
                  as int,
        netScore: null == netScore
            ? _value.netScore
            : netScore // ignore: cast_nullable_to_non_nullable
                  as int,
        userVote: freezed == userVote
            ? _value.userVote
            : userVote // ignore: cast_nullable_to_non_nullable
                  as int?,
        createdAt: freezed == createdAt
            ? _value.createdAt
            : createdAt // ignore: cast_nullable_to_non_nullable
                  as String?,
        actionsRun: null == actionsRun
            ? _value._actionsRun
            : actionsRun // ignore: cast_nullable_to_non_nullable
                  as List<String>,
        analysisCount: null == analysisCount
            ? _value.analysisCount
            : analysisCount // ignore: cast_nullable_to_non_nullable
                  as int,
        pendingRuns: null == pendingRuns
            ? _value.pendingRuns
            : pendingRuns // ignore: cast_nullable_to_non_nullable
                  as int,
        structuredContent: null == structuredContent
            ? _value._structuredContent
            : structuredContent // ignore: cast_nullable_to_non_nullable
                  as Map<String, dynamic>,
      ),
    );
  }
}

/// @nodoc
@JsonSerializable()
class _$IdeaSummaryImpl implements _IdeaSummary {
  const _$IdeaSummaryImpl({
    required this.id,
    required this.referenceCode,
    required this.promptTitle,
    this.summary,
    this.content,
    required this.status,
    this.promptConfigId,
    this.createdById,
    this.instanceId,
    this.parentId,
    this.parentReferenceCode,
    this.parentTitle,
    this.childKind,
    this.contentEditedAt,
    this.commentCount = 0,
    this.upvotes = 0,
    this.downvotes = 0,
    this.netScore = 0,
    this.userVote,
    this.createdAt,
    final List<String> actionsRun = const [],
    this.analysisCount = 0,
    this.pendingRuns = 0,
    final Map<String, dynamic> structuredContent = const <String, dynamic>{},
  }) : _actionsRun = actionsRun,
       _structuredContent = structuredContent;

  factory _$IdeaSummaryImpl.fromJson(Map<String, dynamic> json) =>
      _$$IdeaSummaryImplFromJson(json);

  @override
  final String id;
  @override
  final String referenceCode;
  @override
  final String promptTitle;
  @override
  final String? summary;
  // BUG.162: full raw content from the detail payload (list payloads
  // only carry the excerpt).
  @override
  final String? content;
  @override
  final String status;
  @override
  final String? promptConfigId;
  @override
  final String? createdById;
  @override
  final String? instanceId;
  @override
  final String? parentId;
  // BUG.186: parent association is already returned by Idea.to_dict().
  @override
  final String? parentReferenceCode;
  @override
  final String? parentTitle;
  @override
  final String? childKind;
  // REQ.138: last content-affecting IdeaEdit timestamp.
  @override
  final String? contentEditedAt;
  @override
  @JsonKey()
  final int commentCount;
  @override
  @JsonKey()
  final int upvotes;
  @override
  @JsonKey()
  final int downvotes;
  @override
  @JsonKey()
  final int netScore;
  @override
  final int? userVote;
  @override
  final String? createdAt;
  final List<String> _actionsRun;
  @override
  @JsonKey()
  List<String> get actionsRun {
    if (_actionsRun is EqualUnmodifiableListView) return _actionsRun;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableListView(_actionsRun);
  }

  @override
  @JsonKey()
  final int analysisCount;
  @override
  @JsonKey()
  final int pendingRuns;
  // REQ.132: current structured fields (detail payload only; list
  // payloads without content default to empty).
  final Map<String, dynamic> _structuredContent;
  // REQ.132: current structured fields (detail payload only; list
  // payloads without content default to empty).
  @override
  @JsonKey()
  Map<String, dynamic> get structuredContent {
    if (_structuredContent is EqualUnmodifiableMapView)
      return _structuredContent;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableMapView(_structuredContent);
  }

  @override
  String toString() {
    return 'IdeaSummary(id: $id, referenceCode: $referenceCode, promptTitle: $promptTitle, summary: $summary, content: $content, status: $status, promptConfigId: $promptConfigId, createdById: $createdById, instanceId: $instanceId, parentId: $parentId, parentReferenceCode: $parentReferenceCode, parentTitle: $parentTitle, childKind: $childKind, contentEditedAt: $contentEditedAt, commentCount: $commentCount, upvotes: $upvotes, downvotes: $downvotes, netScore: $netScore, userVote: $userVote, createdAt: $createdAt, actionsRun: $actionsRun, analysisCount: $analysisCount, pendingRuns: $pendingRuns, structuredContent: $structuredContent)';
  }

  @override
  bool operator ==(Object other) {
    return identical(this, other) ||
        (other.runtimeType == runtimeType &&
            other is _$IdeaSummaryImpl &&
            (identical(other.id, id) || other.id == id) &&
            (identical(other.referenceCode, referenceCode) ||
                other.referenceCode == referenceCode) &&
            (identical(other.promptTitle, promptTitle) ||
                other.promptTitle == promptTitle) &&
            (identical(other.summary, summary) || other.summary == summary) &&
            (identical(other.content, content) || other.content == content) &&
            (identical(other.status, status) || other.status == status) &&
            (identical(other.promptConfigId, promptConfigId) ||
                other.promptConfigId == promptConfigId) &&
            (identical(other.createdById, createdById) ||
                other.createdById == createdById) &&
            (identical(other.instanceId, instanceId) ||
                other.instanceId == instanceId) &&
            (identical(other.parentId, parentId) ||
                other.parentId == parentId) &&
            (identical(other.parentReferenceCode, parentReferenceCode) ||
                other.parentReferenceCode == parentReferenceCode) &&
            (identical(other.parentTitle, parentTitle) ||
                other.parentTitle == parentTitle) &&
            (identical(other.childKind, childKind) ||
                other.childKind == childKind) &&
            (identical(other.contentEditedAt, contentEditedAt) ||
                other.contentEditedAt == contentEditedAt) &&
            (identical(other.commentCount, commentCount) ||
                other.commentCount == commentCount) &&
            (identical(other.upvotes, upvotes) || other.upvotes == upvotes) &&
            (identical(other.downvotes, downvotes) ||
                other.downvotes == downvotes) &&
            (identical(other.netScore, netScore) ||
                other.netScore == netScore) &&
            (identical(other.userVote, userVote) ||
                other.userVote == userVote) &&
            (identical(other.createdAt, createdAt) ||
                other.createdAt == createdAt) &&
            const DeepCollectionEquality().equals(
              other._actionsRun,
              _actionsRun,
            ) &&
            (identical(other.analysisCount, analysisCount) ||
                other.analysisCount == analysisCount) &&
            (identical(other.pendingRuns, pendingRuns) ||
                other.pendingRuns == pendingRuns) &&
            const DeepCollectionEquality().equals(
              other._structuredContent,
              _structuredContent,
            ));
  }

  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  int get hashCode => Object.hashAll([
    runtimeType,
    id,
    referenceCode,
    promptTitle,
    summary,
    content,
    status,
    promptConfigId,
    createdById,
    instanceId,
    parentId,
    parentReferenceCode,
    parentTitle,
    childKind,
    contentEditedAt,
    commentCount,
    upvotes,
    downvotes,
    netScore,
    userVote,
    createdAt,
    const DeepCollectionEquality().hash(_actionsRun),
    analysisCount,
    pendingRuns,
    const DeepCollectionEquality().hash(_structuredContent),
  ]);

  /// Create a copy of IdeaSummary
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  @pragma('vm:prefer-inline')
  _$$IdeaSummaryImplCopyWith<_$IdeaSummaryImpl> get copyWith =>
      __$$IdeaSummaryImplCopyWithImpl<_$IdeaSummaryImpl>(this, _$identity);

  @override
  Map<String, dynamic> toJson() {
    return _$$IdeaSummaryImplToJson(this);
  }
}

abstract class _IdeaSummary implements IdeaSummary {
  const factory _IdeaSummary({
    required final String id,
    required final String referenceCode,
    required final String promptTitle,
    final String? summary,
    final String? content,
    required final String status,
    final String? promptConfigId,
    final String? createdById,
    final String? instanceId,
    final String? parentId,
    final String? parentReferenceCode,
    final String? parentTitle,
    final String? childKind,
    final String? contentEditedAt,
    final int commentCount,
    final int upvotes,
    final int downvotes,
    final int netScore,
    final int? userVote,
    final String? createdAt,
    final List<String> actionsRun,
    final int analysisCount,
    final int pendingRuns,
    final Map<String, dynamic> structuredContent,
  }) = _$IdeaSummaryImpl;

  factory _IdeaSummary.fromJson(Map<String, dynamic> json) =
      _$IdeaSummaryImpl.fromJson;

  @override
  String get id;
  @override
  String get referenceCode;
  @override
  String get promptTitle;
  @override
  String? get summary; // BUG.162: full raw content from the detail payload (list payloads
  // only carry the excerpt).
  @override
  String? get content;
  @override
  String get status;
  @override
  String? get promptConfigId;
  @override
  String? get createdById;
  @override
  String? get instanceId;
  @override
  String? get parentId; // BUG.186: parent association is already returned by Idea.to_dict().
  @override
  String? get parentReferenceCode;
  @override
  String? get parentTitle;
  @override
  String? get childKind; // REQ.138: last content-affecting IdeaEdit timestamp.
  @override
  String? get contentEditedAt;
  @override
  int get commentCount;
  @override
  int get upvotes;
  @override
  int get downvotes;
  @override
  int get netScore;
  @override
  int? get userVote;
  @override
  String? get createdAt;
  @override
  List<String> get actionsRun;
  @override
  int get analysisCount;
  @override
  int get pendingRuns; // REQ.132: current structured fields (detail payload only; list
  // payloads without content default to empty).
  @override
  Map<String, dynamic> get structuredContent;

  /// Create a copy of IdeaSummary
  /// with the given fields replaced by the non-null parameter values.
  @override
  @JsonKey(includeFromJson: false, includeToJson: false)
  _$$IdeaSummaryImplCopyWith<_$IdeaSummaryImpl> get copyWith =>
      throw _privateConstructorUsedError;
}

ActionFailure _$ActionFailureFromJson(Map<String, dynamic> json) {
  return _ActionFailure.fromJson(json);
}

/// @nodoc
mixin _$ActionFailure {
  String get actionType => throw _privateConstructorUsedError;
  String get error => throw _privateConstructorUsedError;
  String? get provider => throw _privateConstructorUsedError;
  String? get model => throw _privateConstructorUsedError;
  String? get finishedAt => throw _privateConstructorUsedError;
  bool get hasCurrentResult => throw _privateConstructorUsedError;
  int? get currentVersion => throw _privateConstructorUsedError;
  bool get currentVerified => throw _privateConstructorUsedError;

  /// Serializes this ActionFailure to a JSON map.
  Map<String, dynamic> toJson() => throw _privateConstructorUsedError;

  /// Create a copy of ActionFailure
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  $ActionFailureCopyWith<ActionFailure> get copyWith =>
      throw _privateConstructorUsedError;
}

/// @nodoc
abstract class $ActionFailureCopyWith<$Res> {
  factory $ActionFailureCopyWith(
    ActionFailure value,
    $Res Function(ActionFailure) then,
  ) = _$ActionFailureCopyWithImpl<$Res, ActionFailure>;
  @useResult
  $Res call({
    String actionType,
    String error,
    String? provider,
    String? model,
    String? finishedAt,
    bool hasCurrentResult,
    int? currentVersion,
    bool currentVerified,
  });
}

/// @nodoc
class _$ActionFailureCopyWithImpl<$Res, $Val extends ActionFailure>
    implements $ActionFailureCopyWith<$Res> {
  _$ActionFailureCopyWithImpl(this._value, this._then);

  // ignore: unused_field
  final $Val _value;
  // ignore: unused_field
  final $Res Function($Val) _then;

  /// Create a copy of ActionFailure
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? actionType = null,
    Object? error = null,
    Object? provider = freezed,
    Object? model = freezed,
    Object? finishedAt = freezed,
    Object? hasCurrentResult = null,
    Object? currentVersion = freezed,
    Object? currentVerified = null,
  }) {
    return _then(
      _value.copyWith(
            actionType: null == actionType
                ? _value.actionType
                : actionType // ignore: cast_nullable_to_non_nullable
                      as String,
            error: null == error
                ? _value.error
                : error // ignore: cast_nullable_to_non_nullable
                      as String,
            provider: freezed == provider
                ? _value.provider
                : provider // ignore: cast_nullable_to_non_nullable
                      as String?,
            model: freezed == model
                ? _value.model
                : model // ignore: cast_nullable_to_non_nullable
                      as String?,
            finishedAt: freezed == finishedAt
                ? _value.finishedAt
                : finishedAt // ignore: cast_nullable_to_non_nullable
                      as String?,
            hasCurrentResult: null == hasCurrentResult
                ? _value.hasCurrentResult
                : hasCurrentResult // ignore: cast_nullable_to_non_nullable
                      as bool,
            currentVersion: freezed == currentVersion
                ? _value.currentVersion
                : currentVersion // ignore: cast_nullable_to_non_nullable
                      as int?,
            currentVerified: null == currentVerified
                ? _value.currentVerified
                : currentVerified // ignore: cast_nullable_to_non_nullable
                      as bool,
          )
          as $Val,
    );
  }
}

/// @nodoc
abstract class _$$ActionFailureImplCopyWith<$Res>
    implements $ActionFailureCopyWith<$Res> {
  factory _$$ActionFailureImplCopyWith(
    _$ActionFailureImpl value,
    $Res Function(_$ActionFailureImpl) then,
  ) = __$$ActionFailureImplCopyWithImpl<$Res>;
  @override
  @useResult
  $Res call({
    String actionType,
    String error,
    String? provider,
    String? model,
    String? finishedAt,
    bool hasCurrentResult,
    int? currentVersion,
    bool currentVerified,
  });
}

/// @nodoc
class __$$ActionFailureImplCopyWithImpl<$Res>
    extends _$ActionFailureCopyWithImpl<$Res, _$ActionFailureImpl>
    implements _$$ActionFailureImplCopyWith<$Res> {
  __$$ActionFailureImplCopyWithImpl(
    _$ActionFailureImpl _value,
    $Res Function(_$ActionFailureImpl) _then,
  ) : super(_value, _then);

  /// Create a copy of ActionFailure
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? actionType = null,
    Object? error = null,
    Object? provider = freezed,
    Object? model = freezed,
    Object? finishedAt = freezed,
    Object? hasCurrentResult = null,
    Object? currentVersion = freezed,
    Object? currentVerified = null,
  }) {
    return _then(
      _$ActionFailureImpl(
        actionType: null == actionType
            ? _value.actionType
            : actionType // ignore: cast_nullable_to_non_nullable
                  as String,
        error: null == error
            ? _value.error
            : error // ignore: cast_nullable_to_non_nullable
                  as String,
        provider: freezed == provider
            ? _value.provider
            : provider // ignore: cast_nullable_to_non_nullable
                  as String?,
        model: freezed == model
            ? _value.model
            : model // ignore: cast_nullable_to_non_nullable
                  as String?,
        finishedAt: freezed == finishedAt
            ? _value.finishedAt
            : finishedAt // ignore: cast_nullable_to_non_nullable
                  as String?,
        hasCurrentResult: null == hasCurrentResult
            ? _value.hasCurrentResult
            : hasCurrentResult // ignore: cast_nullable_to_non_nullable
                  as bool,
        currentVersion: freezed == currentVersion
            ? _value.currentVersion
            : currentVersion // ignore: cast_nullable_to_non_nullable
                  as int?,
        currentVerified: null == currentVerified
            ? _value.currentVerified
            : currentVerified // ignore: cast_nullable_to_non_nullable
                  as bool,
      ),
    );
  }
}

/// @nodoc
@JsonSerializable()
class _$ActionFailureImpl implements _ActionFailure {
  const _$ActionFailureImpl({
    required this.actionType,
    required this.error,
    this.provider,
    this.model,
    this.finishedAt,
    this.hasCurrentResult = false,
    this.currentVersion,
    this.currentVerified = false,
  });

  factory _$ActionFailureImpl.fromJson(Map<String, dynamic> json) =>
      _$$ActionFailureImplFromJson(json);

  @override
  final String actionType;
  @override
  final String error;
  @override
  final String? provider;
  @override
  final String? model;
  @override
  final String? finishedAt;
  @override
  @JsonKey()
  final bool hasCurrentResult;
  @override
  final int? currentVersion;
  @override
  @JsonKey()
  final bool currentVerified;

  @override
  String toString() {
    return 'ActionFailure(actionType: $actionType, error: $error, provider: $provider, model: $model, finishedAt: $finishedAt, hasCurrentResult: $hasCurrentResult, currentVersion: $currentVersion, currentVerified: $currentVerified)';
  }

  @override
  bool operator ==(Object other) {
    return identical(this, other) ||
        (other.runtimeType == runtimeType &&
            other is _$ActionFailureImpl &&
            (identical(other.actionType, actionType) ||
                other.actionType == actionType) &&
            (identical(other.error, error) || other.error == error) &&
            (identical(other.provider, provider) ||
                other.provider == provider) &&
            (identical(other.model, model) || other.model == model) &&
            (identical(other.finishedAt, finishedAt) ||
                other.finishedAt == finishedAt) &&
            (identical(other.hasCurrentResult, hasCurrentResult) ||
                other.hasCurrentResult == hasCurrentResult) &&
            (identical(other.currentVersion, currentVersion) ||
                other.currentVersion == currentVersion) &&
            (identical(other.currentVerified, currentVerified) ||
                other.currentVerified == currentVerified));
  }

  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  int get hashCode => Object.hash(
    runtimeType,
    actionType,
    error,
    provider,
    model,
    finishedAt,
    hasCurrentResult,
    currentVersion,
    currentVerified,
  );

  /// Create a copy of ActionFailure
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  @pragma('vm:prefer-inline')
  _$$ActionFailureImplCopyWith<_$ActionFailureImpl> get copyWith =>
      __$$ActionFailureImplCopyWithImpl<_$ActionFailureImpl>(this, _$identity);

  @override
  Map<String, dynamic> toJson() {
    return _$$ActionFailureImplToJson(this);
  }
}

abstract class _ActionFailure implements ActionFailure {
  const factory _ActionFailure({
    required final String actionType,
    required final String error,
    final String? provider,
    final String? model,
    final String? finishedAt,
    final bool hasCurrentResult,
    final int? currentVersion,
    final bool currentVerified,
  }) = _$ActionFailureImpl;

  factory _ActionFailure.fromJson(Map<String, dynamic> json) =
      _$ActionFailureImpl.fromJson;

  @override
  String get actionType;
  @override
  String get error;
  @override
  String? get provider;
  @override
  String? get model;
  @override
  String? get finishedAt;
  @override
  bool get hasCurrentResult;
  @override
  int? get currentVersion;
  @override
  bool get currentVerified;

  /// Create a copy of ActionFailure
  /// with the given fields replaced by the non-null parameter values.
  @override
  @JsonKey(includeFromJson: false, includeToJson: false)
  _$$ActionFailureImplCopyWith<_$ActionFailureImpl> get copyWith =>
      throw _privateConstructorUsedError;
}

/// @nodoc
mixin _$IdeaDetail {
  IdeaSummary get idea => throw _privateConstructorUsedError;
  List<ActionResult> get actions => throw _privateConstructorUsedError;
  List<String> get runningActions => throw _privateConstructorUsedError;
  List<ActionFailure> get actionFailures => throw _privateConstructorUsedError;
  List<Map<String, dynamic>> get editHistory =>
      throw _privateConstructorUsedError;

  /// Create a copy of IdeaDetail
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  $IdeaDetailCopyWith<IdeaDetail> get copyWith =>
      throw _privateConstructorUsedError;
}

/// @nodoc
abstract class $IdeaDetailCopyWith<$Res> {
  factory $IdeaDetailCopyWith(
    IdeaDetail value,
    $Res Function(IdeaDetail) then,
  ) = _$IdeaDetailCopyWithImpl<$Res, IdeaDetail>;
  @useResult
  $Res call({
    IdeaSummary idea,
    List<ActionResult> actions,
    List<String> runningActions,
    List<ActionFailure> actionFailures,
    List<Map<String, dynamic>> editHistory,
  });

  $IdeaSummaryCopyWith<$Res> get idea;
}

/// @nodoc
class _$IdeaDetailCopyWithImpl<$Res, $Val extends IdeaDetail>
    implements $IdeaDetailCopyWith<$Res> {
  _$IdeaDetailCopyWithImpl(this._value, this._then);

  // ignore: unused_field
  final $Val _value;
  // ignore: unused_field
  final $Res Function($Val) _then;

  /// Create a copy of IdeaDetail
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? idea = null,
    Object? actions = null,
    Object? runningActions = null,
    Object? actionFailures = null,
    Object? editHistory = null,
  }) {
    return _then(
      _value.copyWith(
            idea: null == idea
                ? _value.idea
                : idea // ignore: cast_nullable_to_non_nullable
                      as IdeaSummary,
            actions: null == actions
                ? _value.actions
                : actions // ignore: cast_nullable_to_non_nullable
                      as List<ActionResult>,
            runningActions: null == runningActions
                ? _value.runningActions
                : runningActions // ignore: cast_nullable_to_non_nullable
                      as List<String>,
            actionFailures: null == actionFailures
                ? _value.actionFailures
                : actionFailures // ignore: cast_nullable_to_non_nullable
                      as List<ActionFailure>,
            editHistory: null == editHistory
                ? _value.editHistory
                : editHistory // ignore: cast_nullable_to_non_nullable
                      as List<Map<String, dynamic>>,
          )
          as $Val,
    );
  }

  /// Create a copy of IdeaDetail
  /// with the given fields replaced by the non-null parameter values.
  @override
  @pragma('vm:prefer-inline')
  $IdeaSummaryCopyWith<$Res> get idea {
    return $IdeaSummaryCopyWith<$Res>(_value.idea, (value) {
      return _then(_value.copyWith(idea: value) as $Val);
    });
  }
}

/// @nodoc
abstract class _$$IdeaDetailImplCopyWith<$Res>
    implements $IdeaDetailCopyWith<$Res> {
  factory _$$IdeaDetailImplCopyWith(
    _$IdeaDetailImpl value,
    $Res Function(_$IdeaDetailImpl) then,
  ) = __$$IdeaDetailImplCopyWithImpl<$Res>;
  @override
  @useResult
  $Res call({
    IdeaSummary idea,
    List<ActionResult> actions,
    List<String> runningActions,
    List<ActionFailure> actionFailures,
    List<Map<String, dynamic>> editHistory,
  });

  @override
  $IdeaSummaryCopyWith<$Res> get idea;
}

/// @nodoc
class __$$IdeaDetailImplCopyWithImpl<$Res>
    extends _$IdeaDetailCopyWithImpl<$Res, _$IdeaDetailImpl>
    implements _$$IdeaDetailImplCopyWith<$Res> {
  __$$IdeaDetailImplCopyWithImpl(
    _$IdeaDetailImpl _value,
    $Res Function(_$IdeaDetailImpl) _then,
  ) : super(_value, _then);

  /// Create a copy of IdeaDetail
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? idea = null,
    Object? actions = null,
    Object? runningActions = null,
    Object? actionFailures = null,
    Object? editHistory = null,
  }) {
    return _then(
      _$IdeaDetailImpl(
        idea: null == idea
            ? _value.idea
            : idea // ignore: cast_nullable_to_non_nullable
                  as IdeaSummary,
        actions: null == actions
            ? _value._actions
            : actions // ignore: cast_nullable_to_non_nullable
                  as List<ActionResult>,
        runningActions: null == runningActions
            ? _value._runningActions
            : runningActions // ignore: cast_nullable_to_non_nullable
                  as List<String>,
        actionFailures: null == actionFailures
            ? _value._actionFailures
            : actionFailures // ignore: cast_nullable_to_non_nullable
                  as List<ActionFailure>,
        editHistory: null == editHistory
            ? _value._editHistory
            : editHistory // ignore: cast_nullable_to_non_nullable
                  as List<Map<String, dynamic>>,
      ),
    );
  }
}

/// @nodoc

class _$IdeaDetailImpl implements _IdeaDetail {
  const _$IdeaDetailImpl({
    required this.idea,
    final List<ActionResult> actions = const [],
    final List<String> runningActions = const [],
    final List<ActionFailure> actionFailures = const [],
    final List<Map<String, dynamic>> editHistory = const [],
  }) : _actions = actions,
       _runningActions = runningActions,
       _actionFailures = actionFailures,
       _editHistory = editHistory;

  @override
  final IdeaSummary idea;
  final List<ActionResult> _actions;
  @override
  @JsonKey()
  List<ActionResult> get actions {
    if (_actions is EqualUnmodifiableListView) return _actions;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableListView(_actions);
  }

  final List<String> _runningActions;
  @override
  @JsonKey()
  List<String> get runningActions {
    if (_runningActions is EqualUnmodifiableListView) return _runningActions;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableListView(_runningActions);
  }

  final List<ActionFailure> _actionFailures;
  @override
  @JsonKey()
  List<ActionFailure> get actionFailures {
    if (_actionFailures is EqualUnmodifiableListView) return _actionFailures;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableListView(_actionFailures);
  }

  final List<Map<String, dynamic>> _editHistory;
  @override
  @JsonKey()
  List<Map<String, dynamic>> get editHistory {
    if (_editHistory is EqualUnmodifiableListView) return _editHistory;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableListView(_editHistory);
  }

  @override
  String toString() {
    return 'IdeaDetail(idea: $idea, actions: $actions, runningActions: $runningActions, actionFailures: $actionFailures, editHistory: $editHistory)';
  }

  @override
  bool operator ==(Object other) {
    return identical(this, other) ||
        (other.runtimeType == runtimeType &&
            other is _$IdeaDetailImpl &&
            (identical(other.idea, idea) || other.idea == idea) &&
            const DeepCollectionEquality().equals(other._actions, _actions) &&
            const DeepCollectionEquality().equals(
              other._runningActions,
              _runningActions,
            ) &&
            const DeepCollectionEquality().equals(
              other._actionFailures,
              _actionFailures,
            ) &&
            const DeepCollectionEquality().equals(
              other._editHistory,
              _editHistory,
            ));
  }

  @override
  int get hashCode => Object.hash(
    runtimeType,
    idea,
    const DeepCollectionEquality().hash(_actions),
    const DeepCollectionEquality().hash(_runningActions),
    const DeepCollectionEquality().hash(_actionFailures),
    const DeepCollectionEquality().hash(_editHistory),
  );

  /// Create a copy of IdeaDetail
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  @pragma('vm:prefer-inline')
  _$$IdeaDetailImplCopyWith<_$IdeaDetailImpl> get copyWith =>
      __$$IdeaDetailImplCopyWithImpl<_$IdeaDetailImpl>(this, _$identity);
}

abstract class _IdeaDetail implements IdeaDetail {
  const factory _IdeaDetail({
    required final IdeaSummary idea,
    final List<ActionResult> actions,
    final List<String> runningActions,
    final List<ActionFailure> actionFailures,
    final List<Map<String, dynamic>> editHistory,
  }) = _$IdeaDetailImpl;

  @override
  IdeaSummary get idea;
  @override
  List<ActionResult> get actions;
  @override
  List<String> get runningActions;
  @override
  List<ActionFailure> get actionFailures;
  @override
  List<Map<String, dynamic>> get editHistory;

  /// Create a copy of IdeaDetail
  /// with the given fields replaced by the non-null parameter values.
  @override
  @JsonKey(includeFromJson: false, includeToJson: false)
  _$$IdeaDetailImplCopyWith<_$IdeaDetailImpl> get copyWith =>
      throw _privateConstructorUsedError;
}

ActionResult _$ActionResultFromJson(Map<String, dynamic> json) {
  return _ActionResult.fromJson(json);
}

/// @nodoc
mixin _$ActionResult {
  String get id => throw _privateConstructorUsedError;
  String get actionType => throw _privateConstructorUsedError;
  int get version => throw _privateConstructorUsedError;
  bool get isCurrent => throw _privateConstructorUsedError;
  String? get targetId => throw _privateConstructorUsedError;
  Map<String, dynamic>? get output =>
      throw _privateConstructorUsedError; // REQ.131: provider/model that produced this result (API already
  // returns provider_used/model_used; previously dropped here).
  String? get providerUsed => throw _privateConstructorUsedError;
  String? get modelUsed =>
      throw _privateConstructorUsedError; // REQ.138: derived from IdeaEdit timestamps; stale results stay usable.
  bool get stale => throw _privateConstructorUsedError;
  String? get staleReason => throw _privateConstructorUsedError;

  /// Serializes this ActionResult to a JSON map.
  Map<String, dynamic> toJson() => throw _privateConstructorUsedError;

  /// Create a copy of ActionResult
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  $ActionResultCopyWith<ActionResult> get copyWith =>
      throw _privateConstructorUsedError;
}

/// @nodoc
abstract class $ActionResultCopyWith<$Res> {
  factory $ActionResultCopyWith(
    ActionResult value,
    $Res Function(ActionResult) then,
  ) = _$ActionResultCopyWithImpl<$Res, ActionResult>;
  @useResult
  $Res call({
    String id,
    String actionType,
    int version,
    bool isCurrent,
    String? targetId,
    Map<String, dynamic>? output,
    String? providerUsed,
    String? modelUsed,
    bool stale,
    String? staleReason,
  });
}

/// @nodoc
class _$ActionResultCopyWithImpl<$Res, $Val extends ActionResult>
    implements $ActionResultCopyWith<$Res> {
  _$ActionResultCopyWithImpl(this._value, this._then);

  // ignore: unused_field
  final $Val _value;
  // ignore: unused_field
  final $Res Function($Val) _then;

  /// Create a copy of ActionResult
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? id = null,
    Object? actionType = null,
    Object? version = null,
    Object? isCurrent = null,
    Object? targetId = freezed,
    Object? output = freezed,
    Object? providerUsed = freezed,
    Object? modelUsed = freezed,
    Object? stale = null,
    Object? staleReason = freezed,
  }) {
    return _then(
      _value.copyWith(
            id: null == id
                ? _value.id
                : id // ignore: cast_nullable_to_non_nullable
                      as String,
            actionType: null == actionType
                ? _value.actionType
                : actionType // ignore: cast_nullable_to_non_nullable
                      as String,
            version: null == version
                ? _value.version
                : version // ignore: cast_nullable_to_non_nullable
                      as int,
            isCurrent: null == isCurrent
                ? _value.isCurrent
                : isCurrent // ignore: cast_nullable_to_non_nullable
                      as bool,
            targetId: freezed == targetId
                ? _value.targetId
                : targetId // ignore: cast_nullable_to_non_nullable
                      as String?,
            output: freezed == output
                ? _value.output
                : output // ignore: cast_nullable_to_non_nullable
                      as Map<String, dynamic>?,
            providerUsed: freezed == providerUsed
                ? _value.providerUsed
                : providerUsed // ignore: cast_nullable_to_non_nullable
                      as String?,
            modelUsed: freezed == modelUsed
                ? _value.modelUsed
                : modelUsed // ignore: cast_nullable_to_non_nullable
                      as String?,
            stale: null == stale
                ? _value.stale
                : stale // ignore: cast_nullable_to_non_nullable
                      as bool,
            staleReason: freezed == staleReason
                ? _value.staleReason
                : staleReason // ignore: cast_nullable_to_non_nullable
                      as String?,
          )
          as $Val,
    );
  }
}

/// @nodoc
abstract class _$$ActionResultImplCopyWith<$Res>
    implements $ActionResultCopyWith<$Res> {
  factory _$$ActionResultImplCopyWith(
    _$ActionResultImpl value,
    $Res Function(_$ActionResultImpl) then,
  ) = __$$ActionResultImplCopyWithImpl<$Res>;
  @override
  @useResult
  $Res call({
    String id,
    String actionType,
    int version,
    bool isCurrent,
    String? targetId,
    Map<String, dynamic>? output,
    String? providerUsed,
    String? modelUsed,
    bool stale,
    String? staleReason,
  });
}

/// @nodoc
class __$$ActionResultImplCopyWithImpl<$Res>
    extends _$ActionResultCopyWithImpl<$Res, _$ActionResultImpl>
    implements _$$ActionResultImplCopyWith<$Res> {
  __$$ActionResultImplCopyWithImpl(
    _$ActionResultImpl _value,
    $Res Function(_$ActionResultImpl) _then,
  ) : super(_value, _then);

  /// Create a copy of ActionResult
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? id = null,
    Object? actionType = null,
    Object? version = null,
    Object? isCurrent = null,
    Object? targetId = freezed,
    Object? output = freezed,
    Object? providerUsed = freezed,
    Object? modelUsed = freezed,
    Object? stale = null,
    Object? staleReason = freezed,
  }) {
    return _then(
      _$ActionResultImpl(
        id: null == id
            ? _value.id
            : id // ignore: cast_nullable_to_non_nullable
                  as String,
        actionType: null == actionType
            ? _value.actionType
            : actionType // ignore: cast_nullable_to_non_nullable
                  as String,
        version: null == version
            ? _value.version
            : version // ignore: cast_nullable_to_non_nullable
                  as int,
        isCurrent: null == isCurrent
            ? _value.isCurrent
            : isCurrent // ignore: cast_nullable_to_non_nullable
                  as bool,
        targetId: freezed == targetId
            ? _value.targetId
            : targetId // ignore: cast_nullable_to_non_nullable
                  as String?,
        output: freezed == output
            ? _value._output
            : output // ignore: cast_nullable_to_non_nullable
                  as Map<String, dynamic>?,
        providerUsed: freezed == providerUsed
            ? _value.providerUsed
            : providerUsed // ignore: cast_nullable_to_non_nullable
                  as String?,
        modelUsed: freezed == modelUsed
            ? _value.modelUsed
            : modelUsed // ignore: cast_nullable_to_non_nullable
                  as String?,
        stale: null == stale
            ? _value.stale
            : stale // ignore: cast_nullable_to_non_nullable
                  as bool,
        staleReason: freezed == staleReason
            ? _value.staleReason
            : staleReason // ignore: cast_nullable_to_non_nullable
                  as String?,
      ),
    );
  }
}

/// @nodoc
@JsonSerializable()
class _$ActionResultImpl implements _ActionResult {
  const _$ActionResultImpl({
    required this.id,
    required this.actionType,
    this.version = 1,
    this.isCurrent = true,
    this.targetId,
    final Map<String, dynamic>? output,
    this.providerUsed,
    this.modelUsed,
    this.stale = false,
    this.staleReason,
  }) : _output = output;

  factory _$ActionResultImpl.fromJson(Map<String, dynamic> json) =>
      _$$ActionResultImplFromJson(json);

  @override
  final String id;
  @override
  final String actionType;
  @override
  @JsonKey()
  final int version;
  @override
  @JsonKey()
  final bool isCurrent;
  @override
  final String? targetId;
  final Map<String, dynamic>? _output;
  @override
  Map<String, dynamic>? get output {
    final value = _output;
    if (value == null) return null;
    if (_output is EqualUnmodifiableMapView) return _output;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableMapView(value);
  }

  // REQ.131: provider/model that produced this result (API already
  // returns provider_used/model_used; previously dropped here).
  @override
  final String? providerUsed;
  @override
  final String? modelUsed;
  // REQ.138: derived from IdeaEdit timestamps; stale results stay usable.
  @override
  @JsonKey()
  final bool stale;
  @override
  final String? staleReason;

  @override
  String toString() {
    return 'ActionResult(id: $id, actionType: $actionType, version: $version, isCurrent: $isCurrent, targetId: $targetId, output: $output, providerUsed: $providerUsed, modelUsed: $modelUsed, stale: $stale, staleReason: $staleReason)';
  }

  @override
  bool operator ==(Object other) {
    return identical(this, other) ||
        (other.runtimeType == runtimeType &&
            other is _$ActionResultImpl &&
            (identical(other.id, id) || other.id == id) &&
            (identical(other.actionType, actionType) ||
                other.actionType == actionType) &&
            (identical(other.version, version) || other.version == version) &&
            (identical(other.isCurrent, isCurrent) ||
                other.isCurrent == isCurrent) &&
            (identical(other.targetId, targetId) ||
                other.targetId == targetId) &&
            const DeepCollectionEquality().equals(other._output, _output) &&
            (identical(other.providerUsed, providerUsed) ||
                other.providerUsed == providerUsed) &&
            (identical(other.modelUsed, modelUsed) ||
                other.modelUsed == modelUsed) &&
            (identical(other.stale, stale) || other.stale == stale) &&
            (identical(other.staleReason, staleReason) ||
                other.staleReason == staleReason));
  }

  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  int get hashCode => Object.hash(
    runtimeType,
    id,
    actionType,
    version,
    isCurrent,
    targetId,
    const DeepCollectionEquality().hash(_output),
    providerUsed,
    modelUsed,
    stale,
    staleReason,
  );

  /// Create a copy of ActionResult
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  @pragma('vm:prefer-inline')
  _$$ActionResultImplCopyWith<_$ActionResultImpl> get copyWith =>
      __$$ActionResultImplCopyWithImpl<_$ActionResultImpl>(this, _$identity);

  @override
  Map<String, dynamic> toJson() {
    return _$$ActionResultImplToJson(this);
  }
}

abstract class _ActionResult implements ActionResult {
  const factory _ActionResult({
    required final String id,
    required final String actionType,
    final int version,
    final bool isCurrent,
    final String? targetId,
    final Map<String, dynamic>? output,
    final String? providerUsed,
    final String? modelUsed,
    final bool stale,
    final String? staleReason,
  }) = _$ActionResultImpl;

  factory _ActionResult.fromJson(Map<String, dynamic> json) =
      _$ActionResultImpl.fromJson;

  @override
  String get id;
  @override
  String get actionType;
  @override
  int get version;
  @override
  bool get isCurrent;
  @override
  String? get targetId;
  @override
  Map<String, dynamic>? get output; // REQ.131: provider/model that produced this result (API already
  // returns provider_used/model_used; previously dropped here).
  @override
  String? get providerUsed;
  @override
  String? get modelUsed; // REQ.138: derived from IdeaEdit timestamps; stale results stay usable.
  @override
  bool get stale;
  @override
  String? get staleReason;

  /// Create a copy of ActionResult
  /// with the given fields replaced by the non-null parameter values.
  @override
  @JsonKey(includeFromJson: false, includeToJson: false)
  _$$ActionResultImplCopyWith<_$ActionResultImpl> get copyWith =>
      throw _privateConstructorUsedError;
}

IdeaComment _$IdeaCommentFromJson(Map<String, dynamic> json) {
  return _IdeaComment.fromJson(json);
}

/// @nodoc
mixin _$IdeaComment {
  String get id => throw _privateConstructorUsedError;
  String get body => throw _privateConstructorUsedError;
  String? get author => throw _privateConstructorUsedError;
  String? get parentId => throw _privateConstructorUsedError;
  String? get phase => throw _privateConstructorUsedError;
  bool? get isIgnored => throw _privateConstructorUsedError;
  String? get createdAt => throw _privateConstructorUsedError;
  List<IdeaComment> get replies => throw _privateConstructorUsedError;
  int? get userVote => throw _privateConstructorUsedError;
  int get upvotes => throw _privateConstructorUsedError;
  int get downvotes => throw _privateConstructorUsedError;
  int get netScore => throw _privateConstructorUsedError;

  /// Serializes this IdeaComment to a JSON map.
  Map<String, dynamic> toJson() => throw _privateConstructorUsedError;

  /// Create a copy of IdeaComment
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  $IdeaCommentCopyWith<IdeaComment> get copyWith =>
      throw _privateConstructorUsedError;
}

/// @nodoc
abstract class $IdeaCommentCopyWith<$Res> {
  factory $IdeaCommentCopyWith(
    IdeaComment value,
    $Res Function(IdeaComment) then,
  ) = _$IdeaCommentCopyWithImpl<$Res, IdeaComment>;
  @useResult
  $Res call({
    String id,
    String body,
    String? author,
    String? parentId,
    String? phase,
    bool? isIgnored,
    String? createdAt,
    List<IdeaComment> replies,
    int? userVote,
    int upvotes,
    int downvotes,
    int netScore,
  });
}

/// @nodoc
class _$IdeaCommentCopyWithImpl<$Res, $Val extends IdeaComment>
    implements $IdeaCommentCopyWith<$Res> {
  _$IdeaCommentCopyWithImpl(this._value, this._then);

  // ignore: unused_field
  final $Val _value;
  // ignore: unused_field
  final $Res Function($Val) _then;

  /// Create a copy of IdeaComment
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? id = null,
    Object? body = null,
    Object? author = freezed,
    Object? parentId = freezed,
    Object? phase = freezed,
    Object? isIgnored = freezed,
    Object? createdAt = freezed,
    Object? replies = null,
    Object? userVote = freezed,
    Object? upvotes = null,
    Object? downvotes = null,
    Object? netScore = null,
  }) {
    return _then(
      _value.copyWith(
            id: null == id
                ? _value.id
                : id // ignore: cast_nullable_to_non_nullable
                      as String,
            body: null == body
                ? _value.body
                : body // ignore: cast_nullable_to_non_nullable
                      as String,
            author: freezed == author
                ? _value.author
                : author // ignore: cast_nullable_to_non_nullable
                      as String?,
            parentId: freezed == parentId
                ? _value.parentId
                : parentId // ignore: cast_nullable_to_non_nullable
                      as String?,
            phase: freezed == phase
                ? _value.phase
                : phase // ignore: cast_nullable_to_non_nullable
                      as String?,
            isIgnored: freezed == isIgnored
                ? _value.isIgnored
                : isIgnored // ignore: cast_nullable_to_non_nullable
                      as bool?,
            createdAt: freezed == createdAt
                ? _value.createdAt
                : createdAt // ignore: cast_nullable_to_non_nullable
                      as String?,
            replies: null == replies
                ? _value.replies
                : replies // ignore: cast_nullable_to_non_nullable
                      as List<IdeaComment>,
            userVote: freezed == userVote
                ? _value.userVote
                : userVote // ignore: cast_nullable_to_non_nullable
                      as int?,
            upvotes: null == upvotes
                ? _value.upvotes
                : upvotes // ignore: cast_nullable_to_non_nullable
                      as int,
            downvotes: null == downvotes
                ? _value.downvotes
                : downvotes // ignore: cast_nullable_to_non_nullable
                      as int,
            netScore: null == netScore
                ? _value.netScore
                : netScore // ignore: cast_nullable_to_non_nullable
                      as int,
          )
          as $Val,
    );
  }
}

/// @nodoc
abstract class _$$IdeaCommentImplCopyWith<$Res>
    implements $IdeaCommentCopyWith<$Res> {
  factory _$$IdeaCommentImplCopyWith(
    _$IdeaCommentImpl value,
    $Res Function(_$IdeaCommentImpl) then,
  ) = __$$IdeaCommentImplCopyWithImpl<$Res>;
  @override
  @useResult
  $Res call({
    String id,
    String body,
    String? author,
    String? parentId,
    String? phase,
    bool? isIgnored,
    String? createdAt,
    List<IdeaComment> replies,
    int? userVote,
    int upvotes,
    int downvotes,
    int netScore,
  });
}

/// @nodoc
class __$$IdeaCommentImplCopyWithImpl<$Res>
    extends _$IdeaCommentCopyWithImpl<$Res, _$IdeaCommentImpl>
    implements _$$IdeaCommentImplCopyWith<$Res> {
  __$$IdeaCommentImplCopyWithImpl(
    _$IdeaCommentImpl _value,
    $Res Function(_$IdeaCommentImpl) _then,
  ) : super(_value, _then);

  /// Create a copy of IdeaComment
  /// with the given fields replaced by the non-null parameter values.
  @pragma('vm:prefer-inline')
  @override
  $Res call({
    Object? id = null,
    Object? body = null,
    Object? author = freezed,
    Object? parentId = freezed,
    Object? phase = freezed,
    Object? isIgnored = freezed,
    Object? createdAt = freezed,
    Object? replies = null,
    Object? userVote = freezed,
    Object? upvotes = null,
    Object? downvotes = null,
    Object? netScore = null,
  }) {
    return _then(
      _$IdeaCommentImpl(
        id: null == id
            ? _value.id
            : id // ignore: cast_nullable_to_non_nullable
                  as String,
        body: null == body
            ? _value.body
            : body // ignore: cast_nullable_to_non_nullable
                  as String,
        author: freezed == author
            ? _value.author
            : author // ignore: cast_nullable_to_non_nullable
                  as String?,
        parentId: freezed == parentId
            ? _value.parentId
            : parentId // ignore: cast_nullable_to_non_nullable
                  as String?,
        phase: freezed == phase
            ? _value.phase
            : phase // ignore: cast_nullable_to_non_nullable
                  as String?,
        isIgnored: freezed == isIgnored
            ? _value.isIgnored
            : isIgnored // ignore: cast_nullable_to_non_nullable
                  as bool?,
        createdAt: freezed == createdAt
            ? _value.createdAt
            : createdAt // ignore: cast_nullable_to_non_nullable
                  as String?,
        replies: null == replies
            ? _value._replies
            : replies // ignore: cast_nullable_to_non_nullable
                  as List<IdeaComment>,
        userVote: freezed == userVote
            ? _value.userVote
            : userVote // ignore: cast_nullable_to_non_nullable
                  as int?,
        upvotes: null == upvotes
            ? _value.upvotes
            : upvotes // ignore: cast_nullable_to_non_nullable
                  as int,
        downvotes: null == downvotes
            ? _value.downvotes
            : downvotes // ignore: cast_nullable_to_non_nullable
                  as int,
        netScore: null == netScore
            ? _value.netScore
            : netScore // ignore: cast_nullable_to_non_nullable
                  as int,
      ),
    );
  }
}

/// @nodoc
@JsonSerializable()
class _$IdeaCommentImpl implements _IdeaComment {
  const _$IdeaCommentImpl({
    required this.id,
    required this.body,
    this.author,
    this.parentId,
    this.phase,
    this.isIgnored,
    this.createdAt,
    final List<IdeaComment> replies = const [],
    this.userVote,
    this.upvotes = 0,
    this.downvotes = 0,
    this.netScore = 0,
  }) : _replies = replies;

  factory _$IdeaCommentImpl.fromJson(Map<String, dynamic> json) =>
      _$$IdeaCommentImplFromJson(json);

  @override
  final String id;
  @override
  final String body;
  @override
  final String? author;
  @override
  final String? parentId;
  @override
  final String? phase;
  @override
  final bool? isIgnored;
  @override
  final String? createdAt;
  final List<IdeaComment> _replies;
  @override
  @JsonKey()
  List<IdeaComment> get replies {
    if (_replies is EqualUnmodifiableListView) return _replies;
    // ignore: implicit_dynamic_type
    return EqualUnmodifiableListView(_replies);
  }

  @override
  final int? userVote;
  @override
  @JsonKey()
  final int upvotes;
  @override
  @JsonKey()
  final int downvotes;
  @override
  @JsonKey()
  final int netScore;

  @override
  String toString() {
    return 'IdeaComment(id: $id, body: $body, author: $author, parentId: $parentId, phase: $phase, isIgnored: $isIgnored, createdAt: $createdAt, replies: $replies, userVote: $userVote, upvotes: $upvotes, downvotes: $downvotes, netScore: $netScore)';
  }

  @override
  bool operator ==(Object other) {
    return identical(this, other) ||
        (other.runtimeType == runtimeType &&
            other is _$IdeaCommentImpl &&
            (identical(other.id, id) || other.id == id) &&
            (identical(other.body, body) || other.body == body) &&
            (identical(other.author, author) || other.author == author) &&
            (identical(other.parentId, parentId) ||
                other.parentId == parentId) &&
            (identical(other.phase, phase) || other.phase == phase) &&
            (identical(other.isIgnored, isIgnored) ||
                other.isIgnored == isIgnored) &&
            (identical(other.createdAt, createdAt) ||
                other.createdAt == createdAt) &&
            const DeepCollectionEquality().equals(other._replies, _replies) &&
            (identical(other.userVote, userVote) ||
                other.userVote == userVote) &&
            (identical(other.upvotes, upvotes) || other.upvotes == upvotes) &&
            (identical(other.downvotes, downvotes) ||
                other.downvotes == downvotes) &&
            (identical(other.netScore, netScore) ||
                other.netScore == netScore));
  }

  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  int get hashCode => Object.hash(
    runtimeType,
    id,
    body,
    author,
    parentId,
    phase,
    isIgnored,
    createdAt,
    const DeepCollectionEquality().hash(_replies),
    userVote,
    upvotes,
    downvotes,
    netScore,
  );

  /// Create a copy of IdeaComment
  /// with the given fields replaced by the non-null parameter values.
  @JsonKey(includeFromJson: false, includeToJson: false)
  @override
  @pragma('vm:prefer-inline')
  _$$IdeaCommentImplCopyWith<_$IdeaCommentImpl> get copyWith =>
      __$$IdeaCommentImplCopyWithImpl<_$IdeaCommentImpl>(this, _$identity);

  @override
  Map<String, dynamic> toJson() {
    return _$$IdeaCommentImplToJson(this);
  }
}

abstract class _IdeaComment implements IdeaComment {
  const factory _IdeaComment({
    required final String id,
    required final String body,
    final String? author,
    final String? parentId,
    final String? phase,
    final bool? isIgnored,
    final String? createdAt,
    final List<IdeaComment> replies,
    final int? userVote,
    final int upvotes,
    final int downvotes,
    final int netScore,
  }) = _$IdeaCommentImpl;

  factory _IdeaComment.fromJson(Map<String, dynamic> json) =
      _$IdeaCommentImpl.fromJson;

  @override
  String get id;
  @override
  String get body;
  @override
  String? get author;
  @override
  String? get parentId;
  @override
  String? get phase;
  @override
  bool? get isIgnored;
  @override
  String? get createdAt;
  @override
  List<IdeaComment> get replies;
  @override
  int? get userVote;
  @override
  int get upvotes;
  @override
  int get downvotes;
  @override
  int get netScore;

  /// Create a copy of IdeaComment
  /// with the given fields replaced by the non-null parameter values.
  @override
  @JsonKey(includeFromJson: false, includeToJson: false)
  _$$IdeaCommentImplCopyWith<_$IdeaCommentImpl> get copyWith =>
      throw _privateConstructorUsedError;
}
