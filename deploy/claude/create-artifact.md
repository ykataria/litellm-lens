# Create the dashboard artifact (run once)

Start an interactive Claude Code session in the repository root, signed in with a
claude.ai account (`/login`). API keys and gateway tokens cannot publish artifacts.
Then either paste everything below the line, or type:

    Follow the steps in deploy/claude/create-artifact.md

To try it without a database, add `--sample` to the export command in step 1. The
artifact then shows invented data. (The `sample` capability in step 2 is unrelated:
it is the claude.ai feature that lets the page ask Claude.)

---

Create the LLM spend dashboard as a private claude.ai artifact.

1. Run `.venv/bin/litellm-lens export --site out/artifact --fragment` in the repository
   root. Stop and tell me if it fails.
2. Publish a new artifact with the Artifact tool: `file_path` = `out/artifact/index.html`,
   `files` = `{"data.json": "out/artifact/data.json"}`, `title` = "LLM spend",
   `icon` = "chart", and `capabilities` = `{"sample": {}}` so the page's
   "Ask about this data" box can ask Claude.
3. Write the new artifact's URL, and nothing else, to the file `.artifact-url` in the
   repository root (it is git-ignored).
4. Reply with the URL.
