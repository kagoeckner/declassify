# Project history and repository integration

For the chronological commit log and verified push/remote-publication records,
see [`PROJECT_HISTORY.txt`](PROJECT_HISTORY.txt). The log identifies its evidence
and snapshot cutoffs; commit dates are not treated as push timestamps.

`declassify` began as the Ethics in AI 504 summer project. The existing public
website remains at the repository root. The Cloud Computing 510 iteration is now
maintained in [`cloud/`](cloud/).

The integration retains both original histories:

- Public website checkpoint: `31d5d8524fa16a66b479507ccb5fd8c9e44a3008`.
- Local cloud application checkpoint: `738d5d335015095afeb548b74eafff0de3bf60fc`,
  with 39 existing commits.
- History integration: `f2a8a4b7e3f6bc0922e41c486f59ea3e78746fc1`, importing the
  cloud tree into `cloud/` without squashing or rewriting the original commits.

Older cloud commits retain their original paths at the former repository root.
Their commit IDs, parent relationships, authors and recorded dates are preserved.
New commits use the current `cloud/` location. Later reviewed working-tree changes
are recorded as new commits during this integration, using their actual commit
time; they are not presented as additional historical workdays.

To inspect the development sequence after cloning:

```sh
git log --graph --oneline --all
git log --oneline 738d5d335015095afeb548b74eafff0de3bf60fc
git show 738d5d335015095afeb548b74eafff0de3bf60fc:README.md
```

The reused application baseline is separately documented in
[`cloud/ATTRIBUTION.md`](cloud/ATTRIBUTION.md). Its source manifest identifies
copied material; the cloud iteration extends that baseline rather than claiming
it as new cloud-course implementation.

The `education` repository includes this repository as a submodule. Commit and
push project changes here first, then update the recorded submodule commit in
`education`. A direct clone of this repository contains the application and
existing website; the professor can read this repository independently.

Private operator configuration, runtime databases and current local-only
recordings are not part of the published source. The previous `cloud_app`
working directory is retained locally as a migration backup, including its
existing private state. The live AWS deployment is independent of this source
organization change.
