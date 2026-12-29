# Database Schema

Metadata schema after migrations 001 through 007.

---

## experiments

| Column          | Type      | Notes                          |
|-----------------|-----------|--------------------------------|
| `id`            | TEXT      | Primary key                    |
| `name`          | TEXT      |                                |
| `created_at`    | TIMESTAMP | Default: current timestamp     |
| `status`        | TEXT      | Lifecycle: `'active'` / `'completed'` / `'error'` |
| `tags`          | TEXT      | JSON string                    |
| `group_id`      | TEXT      | FK → `experiment_groups.id`    |
| `static_params` | TEXT      | JSON string                    |
| `dynamic_params`| TEXT      | JSON string                    |
| `duration`      | REAL      |                                |
| `description`   | TEXT      |                                |
| `source`        | TEXT      | Added in migration 004         |
| `metadata`      | TEXT      | JSON string; free-form per-experiment key→value store. Added in migration 005 |
| `layout`        | TEXT      | Own layout as JSON. NULL follows the group. |
| `alive_ms`      | INTEGER   | Last alive signal in Unix milliseconds |
| `rerun_of`      | TEXT      | Original experiment ID |
| `rerun_step`    | INTEGER   | Checkpoint step |
| `upload_status` | TEXT      | One of `unknown` / `not_uploaded` / `uploading` / `uploaded` / `failed`. Added in migration 005 |

---

## models

| Column          | Type      | Notes                                        |
|-----------------|-----------|----------------------------------------------|
| `id`            | TEXT      | Primary key                                  |
| `name`          | TEXT      |                                              |
| `created_at`    | TIMESTAMP | Default: current timestamp                   |
| `tags`          | TEXT      | JSON string                                  |
| `path`          | TEXT      |                                              |
| `experiment_id` | TEXT      | FK → `experiments.id` ON DELETE CASCADE      |
| `size`          | INTEGER   | Added in migration 003                       |
| `source`        | TEXT      | Added in migration 004                       |
| `description`   | TEXT      | Added in migration 004                       |

---

## experiment_groups

| Column          | Type      | Notes                          |
|-----------------|-----------|--------------------------------|
| `id`            | TEXT      | Primary key                    |
| `name`          | TEXT      | Unique index                   |
| `description`   | TEXT      |                                |
| `created_at`    | TIMESTAMP | Default: current timestamp     |
| `tags`          | TEXT      | Added in migration 002         |
| `last_modified` | TIMESTAMP | Default: current timestamp, added in migration 002 |
| `layout`        | TEXT      | Group layout as JSON. NULL means automatic order. |

---

## schema_migrations

| Column       | Type      | Notes                      |
|--------------|-----------|----------------------------|
| `version`    | INTEGER   | Primary key                |
| `applied_at` | TIMESTAMP | Default: current timestamp |

---

## Relationships

```
experiment_groups
    └── experiments (group_id → experiment_groups.id)
            └── models (experiment_id → experiments.id, ON DELETE CASCADE)
```

---

## Migration history

| Version | Description                                   |
|---------|-----------------------------------------------|
| 001     | Initial schema (experiments, experiment_groups) |
| 002     | Fixed group relationship, added models table  |
| 003     | Added `size` column to models                 |
| 004     | Added `source` to experiments and models, `description` to models |
| 005     | Added `metadata` (JSON) and `upload_status` to experiments; backfills existing rows to `upload_status='unknown'` |
| 006     | Added remote artifact mappings |
| 007     | Added group and experiment layouts, liveness and re-run references |
