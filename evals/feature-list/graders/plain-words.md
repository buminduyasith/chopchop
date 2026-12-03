---
type: llm
focus: {source: file, path: "_chopchop/lists/001-refund-extras/list.md"}
weight: 2
---

Ignore the YAML front matter and the HTML comment markers: chopchop writes those.
PASS if: the list has a Summary of a few short lines; it has one to three features, each a "Feature N: Name" section with what the user gets, what they see and how to use it; the refund reason and the refund export for support are both covered; and it reads like a product note for a user, with short plain sentences.
FAIL if the list has code, file names, paths, backticks or tech words (API, endpoint, database, schema, JSON, SQL, HTTP, backend, frontend, repo, migration), if a feature is missing, or if the text is long, vague or full of jargon.
