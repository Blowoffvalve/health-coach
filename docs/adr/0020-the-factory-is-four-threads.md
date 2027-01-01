# The factory is four threads that talk only through the issue tracker

Decided 2026-12-30 by the owner. Changed 2026-12-31: after a conflict with `main`, only the merge is reviewed. Changes how ADR 0012 is carried out, not what the factory may merge.

The builder used to take an issue all the way: build, review, wait for CI, merge, wait for the deploy, publish the app. Only looking at screens ran beside it. So while one issue was reviewed or shipped, nothing was built.

Now four threads run at the same time, and each works on one issue at a time:

- **implement** builds, and repairs whatever another thread sends back,
- **review** reads the code in a new session, and waits for CI,
- **app-validate** looks at the screens, if the change shows on them,
- **ship** asks the owner where that is needed, merges, waits for the deploy and publishes the app.

They hand work over only on GitHub: a label on the PR says whose turn it is, and a comment says what was found. None reads another's files on the Mac.

## Consequences

- Four issues can move at once, each at a different stage. Two are never built at once.
- **Code is public before it is reviewed**, because the reviewer gets it from the PR. ADR 0012 had it the other way round. Every push is still checked first for this Mac's private values. Nothing is merged without the review.
- What a later thread needs, such as the reviewer's reasons to ask the owner and the checks for a real phone, is on the PR, which is public.
- Anybody can comment on a public repository, so a thread trusts only the owner's account, and knows the factory's own comments by a hidden last line.
- Nothing stops new issues while others wait for the owner. More open PRs mean more conflicts with `main`, which go back to implement.
- **After a conflict, the reviewer reads only the merge**, and how the PR goes with what came in from `main`, if the PR had passed and nothing but `main` went in since. In the first 3 days 22 of 69 reviews were full ones repeated for a conflict, 2.4 hours in all. A review is still needed there: after 4 of 24 conflicts the next one found a problem. The price is that what the first review missed is less likely to be found by a second.

Turned down: several builders at once, several sessions on one issue, and a limit on how many issues wait for the owner.
