import 'package:brainstormer/features/ideas/widgets/comment_vote_control.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  Widget wrap(Widget child) => MaterialApp(home: Scaffold(body: child));

  testWidgets('comment vote control renders the score and fires upvote',
      (tester) async {
    int? voted;
    await tester.pumpWidget(
      wrap(
        CommentVoteControl(
          commentId: 'c1',
          netScore: 2,
          userVote: 1,
          upvotes: 3,
          downvotes: 1,
          busy: false,
          onVote: (d) => voted = d,
        ),
      ),
    );
    expect(find.text('2'), findsOneWidget);
    await tester.tap(find.byKey(const Key('comment_vote_up_c1')));
    await tester.pump();
    expect(voted, 1);
  });

  testWidgets('comment vote control fires downvote with -1', (tester) async {
    int? voted;
    await tester.pumpWidget(
      wrap(
        CommentVoteControl(
          commentId: 'c2',
          netScore: -1,
          userVote: null,
          upvotes: 0,
          downvotes: 1,
          busy: false,
          onVote: (d) => voted = d,
        ),
      ),
    );
    await tester.tap(find.byKey(const Key('comment_vote_down_c2')));
    await tester.pump();
    expect(voted, -1);
  });

  testWidgets('comment vote control disables buttons while busy', (tester) async {
    var fired = false;
    await tester.pumpWidget(
      wrap(
        CommentVoteControl(
          commentId: 'c3',
          netScore: 0,
          userVote: null,
          upvotes: 0,
          downvotes: 0,
          busy: true,
          onVote: (d) => fired = true,
        ),
      ),
    );
    await tester.tap(find.byKey(const Key('comment_vote_up_c3')));
    await tester.pump();
    expect(fired, isFalse);
  });
}
