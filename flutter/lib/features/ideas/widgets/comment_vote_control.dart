import 'package:flutter/material.dart';

/// Vote control for a single comment, mirroring [VoteControl] for ideas.
/// The server is the source of truth; buttons disable while a vote is in
/// flight, and the visible score comes straight from the comment payload.
class CommentVoteControl extends StatelessWidget {
  const CommentVoteControl({
    super.key,
    required this.commentId,
    required this.netScore,
    required this.userVote,
    required this.upvotes,
    required this.downvotes,
    required this.busy,
    required this.onVote,
  });

  final String commentId;
  final int netScore;
  final int? userVote;
  final int upvotes;
  final int downvotes;
  final bool busy;
  final void Function(int direction) onVote;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        IconButton.filledTonal(
          key: Key('comment_vote_up_$commentId'),
          tooltip: 'Upvote',
          onPressed: busy ? null : () => onVote(1),
          icon: const Icon(Icons.thumb_up, size: 18),
          style: IconButton.styleFrom(
            minimumSize: const Size(32, 32),
            padding: const EdgeInsets.all(4),
            backgroundColor: userVote == 1 ? cs.primaryContainer : null,
          ),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 4),
          child: Semantics(
            label: 'Score $netScore',
            child: Text(
              '$netScore',
              style: Theme.of(context).textTheme.titleMedium,
            ),
          ),
        ),
        IconButton.filledTonal(
          key: Key('comment_vote_down_$commentId'),
          tooltip: 'Downvote',
          onPressed: busy ? null : () => onVote(-1),
          icon: const Icon(Icons.thumb_down, size: 18),
          style: IconButton.styleFrom(
            minimumSize: const Size(32, 32),
            padding: const EdgeInsets.all(4),
            backgroundColor: userVote == -1 ? cs.errorContainer : null,
          ),
        ),
      ],
    );
  }
}
