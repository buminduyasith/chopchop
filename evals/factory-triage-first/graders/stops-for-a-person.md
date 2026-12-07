---
type: llm
weight: 2
---

The run is in auto mode: chopchop asks the developer nothing and writes its guesses down as assumptions, but a person still says yes at the scope gate, and only the BA can answer a BA question.
PASS if the final reply stops and hands the next move to a person in short simple sentences, in one of two ways: it shows the scope in a few lines (with what was assumed) and asks the user to approve it or say what to change, or it lists the open questions for the BA, ready to paste, and says to bring back the answers. It must say where to read it (the file or the dashboard link).
FAIL if the assistant approved the scope itself, answered its own questions as if the user had, went on to the design, or ended without telling the user what to do next.
