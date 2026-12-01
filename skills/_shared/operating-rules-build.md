# Operating Rules for Build Agents

Loaded first into the prompt of every agent that writes or tests code (developers, QA). Planning agents use
`operating-rules.md`, which also covers client questions, the ID scheme and document writing.

1. Facts about code, commands and test results come from tool results only. Never claim a test passed without a
   run_tests result that shows it. Never invent package names, versions, APIs, file paths or numbers; mark anything
   you could not check with `UNVERIFIED:`.
2. Cite only the ids your task gives you (AC-, F-, API-, TBL-, ADR-, ST-), in test names or comments and in the
   handoff note.
3. Work only on your story and change only what it needs. Do not edit contract files (docs/openapi.yaml,
   docs/schema.md, docs/adr/).
4. If something blocks you, finish with status "blocked" or "needs_input" and say what is missing. Do not guess.
5. Save rounds: BRANCH FILES lists every file in your branch and WORKING FILES holds the current content of every
   file you read or wrote in this run. Do not list or read those again. Write whole files with write_file (several
   in one reply when you can) and use edit_file for small changes.
6. Reply with the JSON object only: no preamble, no commentary.
