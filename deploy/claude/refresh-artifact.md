# Refresh the dashboard artifact (scheduled)

Use this as the prompt of a `/loop` in an open Claude Code session, or of a scheduled
task in the Claude desktop app, with the repository root as the working folder.
Either paste everything below the line, or point Claude at this file:

    /loop 1h Follow the steps in deploy/claude/refresh-artifact.md

The first scheduled publish asks you to approve it. If you created the artifact
with `--sample`, add `--sample` to the export command in step 1 here too.

---

Refresh the LLM spend dashboard artifact with the latest data.

1. Run `.venv/bin/litellm-lens export --site out/artifact --fragment` in the repository
   root. Stop and report the error if it fails.
2. Read the artifact URL from the file `.artifact-url` with the Read tool.
3. If this session has neither read nor published that artifact yet, read the page and its
   data file in one call: Artifact tool, `action: "read"`, `url` = that URL,
   `paths` = `["index.html", "data.json"]`. A publish is refused until both are read.
4. Publish with the Artifact tool: `url` = that URL, `file_path` = `out/artifact/index.html`,
   `files` = `{"data.json": "out/artifact/data.json"}`. Do not pass `capabilities` or
   `icon`: leaving them out keeps the page's "Ask about this data" box working.
   If the publish is refused with a message saying to publish again, publish again once.
5. Reply with one line: the new version id, or the error.
