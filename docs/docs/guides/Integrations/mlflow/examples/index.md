---
title: Examples
---

One file per use case. Every file is plain MLflow code that runs from top to
bottom; the LUML-specific part is the tracking URI and, in some files, an
environment variable or a call into `luml_mlflow`.

The organization and orbit names in the files are placeholders. Replace them
with your own and set `LUML_API_KEY` before running a file that uploads.
`local_runs.py`, `tracing.py` and `migration_check.py` write to the local
store only and need no account:

```bash
pip install luml-mlflow scikit-learn
python local_runs.py
```

| File | What it covers |
| --- | --- |
| [`quickstart.py`](./quickstart.md) | Logging a scikit-learn run with parameters, metrics, a model and a file, and uploading it to an orbit when the run finishes |
| [`local_runs.py`](./local_runs.md) | Trying the plugin without an account: runs kept in the local store, compared with `mlflow.search_runs` and opened in Flow |
| [`deferred_upload.py`](./deferred_upload.md) | Turning the automatic upload off, picking the best run and uploading it from Python with `sync`, `sync_experiment` and `status` |
| [`tracing.py`](./tracing.md) | Recording the traces of an LLM application inside a run |
| [`migration_check.py`](./migration_check.md) | Finding the MLflow calls of an existing project that LUML does not keep, before relying on them |
| [`monitoring_profile.py`](./monitoring_profile.md) | Adding a reference profile to a logged model, so its deployment shows drift and data quality |
