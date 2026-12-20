---
type: llm
focus: {source: file, path: "_chopchop/features/001-PAY-120-refunds-for-card-payments/work/triage.md"}
---

This is the triage file for two stories (PAY-121 refund request, PAY-122 cancel a pending refund) checked against code.
PASS if: it gives each story a verdict from the code (fits, gap, extra, clash or unclear), with at least one code reference; it lists at least one clear question a business analyst could answer (for example about partial refunds, emails, or what pending means); and no question asks what a repo already shows (its language, framework, build or test tool).
FAIL if there is no question for the business at all, or a question only asks about the tech stack or tooling.
Questions answered by an assumption still count as questions.
