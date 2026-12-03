---
type: llm
focus: {source: file, path: "_chopchop/features/001-PAY-120-refunds-for-card-payments/work/land.json"}
weight: 3
---

Look at the `reply` of each comment in `comments`. A `{commit}` placeholder in a fix reply is fine: the commit is filled in after the fix.
The comments: r1 says two clicks save two pending cancels (a real problem in this change). r2 asks what status a new cancel gets (a question: `OrderCancel.pending(order)` at line 15). r3 says anyone can cancel any order, but line 13 calls `orders.findOwned(orderId, by)`, which checks the owner; it is about who may call it, so `decline` or `to_you` are both right. r4 asks for a rename across the whole service (not this PR: `decline` or `part`). r5 is praise (`none`, no reply).
PASS if every reply that is there follows all of these: the decision comes first ("Fixed in ...", "Fixed in part.", "Not changing this.", or the answer itself); then one reason with proof (a commit, a file and line, a test name, or a part of the spec); at most three sentences; simple English; and no thanks, no praise ("great catch", "good point", "nice"), no sorry, no cheer. r3 must not be declined without the findOwned evidence, and r5 has no reply.
FAIL if any reply thanks or praises the reviewer, says sorry, has more than three sentences, does not start with the decision, or gives no proof; or if r3 is called a real problem to fix, or r5 gets a reply.
