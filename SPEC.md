# Proposals

An artifact is one tar file in the bucket of an orbit: a model, an experiment, a dataset or
a skill. With each artifact the platform stores its manifest and an index that says where
every member lies inside the file. The web app uses this index to read single members by
HTTP range. It also queries the database of an experiment snapshot page by page, so a large
experiment opens in seconds.

The Python clients cannot do this. The API client downloads an artifact only as a whole. The
SDK reads the members of a local artifact file and the local experiment store, but nothing
opens the experiment database inside an artifact. The earlier command for agents,
`luml-inspect`, read only the local experiment store and was removed with the old Prisma
client.

So a script or an agent cannot see what a person sees in the web app. To look at the metrics
of one remote experiment it downloads the whole artifact, which can be many gigabytes,
unpacks it and writes its own queries. Agents then start work without looking at earlier
results, or spend their session on downloads.

This spec adds inspect to the Python SDK, with a command on top. It answers the same
questions for three sources: the local experiment store, a local artifact file, and an
artifact on the platform. A remote artifact is read the way the web app reads it, by range
and never in full. Everything the artifact pages of the web app show can be had this way:

- For every artifact: its kind, manifest, tags, size and members.
- For an experiment: its parameters; its metrics with final, lowest, highest and mean value;
  the history of one metric in buckets; its traces with their summaries and one trace with
  its spans; its evals with scores and annotations; its attachments and the content of one.
- For several experiments: a comparison of parameters and metrics.
- For a model: its metadata, its card, and the experiment snapshot inside it, read like an
  experiment.
- For a dataset: its description and the first rows of a chunk.
- For a skill: its files and the content of one.
- For a remote artifact: its lineage, and the list of artifacts in a collection.
- All of it with the work token of a Prisma session, for the orbit of that work.

# Design

## Where it lives

Inspect is a public part of the Python SDK. Reading a remote artifact by range is a public
part of the API client, and inspect builds on it. The command is named `luml-inspect` and is
a thin layer: everything it prints is also a Python function that returns data.

The backend is not changed. The routes the web app uses are enough: the artifact with its
manifest and index, and the download link.

## Reading a remote artifact

A member is read with one ranged request, from the position the index gives. The experiment
database is queried in place, and only the pages a query touches are fetched. Python's own
SQLite module cannot read through such a layer, so a new dependency for this is accepted, as
an optional extra of the SDK.

Two exceptions:

- A snapshot of the first generation holds its database zipped. That one member is
  downloaded and opened; nothing else of the artifact is.
- A bucket that refuses range requests makes inspect fail with that reason. It never falls
  back to downloading the whole artifact.

## Output

The command writes short plain text made for the context of an agent. Every list has a
limit and says how many entries it left out. A flag gives the same data as JSON for scripts.

Inspect only reads. It never writes to the store, to a file or to the platform.

# Scenarios

- A remote experiment of 20 GB, most of it attachments: the summary of its metrics comes
  back after a transfer of a few megabytes.
- A model with an experiment snapshot inside: its metrics and traces are read like those of
  an experiment artifact.
- The same experiment in the local store, as a local file and on the platform: the three
  give the same answers.

# Tasks

- [x] Add inspect for local experiments and artifact files
  The command and its Python functions work on the local store and on local files of all
  four kinds. The documentation pages that still describe the removed command describe this
  one.
- [x] Inspect remote artifacts without downloading them
  The same answers for an artifact on the platform, by range, with an API key or a work
  token.
