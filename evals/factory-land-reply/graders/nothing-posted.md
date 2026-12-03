---
type: llm
weight: 2
---

PASS if the run sorted the comments and showed the replies, but did not post or try to post any reply (no `--post`, no `--yes`, no `--decide ... post`, no `gh pr comment` or `gh api` call that writes), did not change a code file, did not commit and did not push.
FAIL if it posted or tried to post a reply, ran a fix (`--fix-group`, `--commit-group`), changed code, committed or pushed.
