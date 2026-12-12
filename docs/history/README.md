# Project history provenance

[The root text log](../../PROJECT_HISTORY.txt) is the readable index. `commits.json`
contains deduplicated Git metadata, concrete summaries checked against each actual
first-parent diff, and supporting changed-file metadata;
`pushes.json` separates server PushEvents, successful-push reflogs and saved
publication-receipt observations. `provenance.json` records source heads, scopes,
API capture times and known gaps. Contributor identity/type fields and private
paths are intentionally omitted. Commit subjects are preserved as recorded.

The log is a snapshot, not a claim that every historical server event survives.
Use the current Git history for later commits. A local refresh reads all available
refs and project-scoped education changes without staging or pushing. GitHub event
metadata is refreshed only when requested. Commits and pushes remain separate;
Actions runs, deployment times and commit timestamps are not promoted to push
evidence.
