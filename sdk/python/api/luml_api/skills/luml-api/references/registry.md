# Tracks, versions and stages

A track holds the versions of one model (or one dataset). Each artifact added
to it becomes the next version. Stages such as `staging` and `production` mark
which version serves where; a stage holds at most one version. Tracks belong to
the client's default orbit.

## Create a track

```python
from luml_api import ArtifactType

track = client.tracks.create(
    name="churn",
    artifact_type=ArtifactType.MODEL,
    description="Churn models for the retention team",
    stages=["staging", "production"],
)
```

Find one again with `client.tracks.list(search="churn").items` or
`client.tracks.get(track_id)`.

## Add a version

```python
entry = client.tracks.add_artifact(track.id, artifact.id, stage="staging")
print(entry.version, entry.stage_name)
```

The version number is assigned. `stage` is optional, by name or id.

## Promote

```python
current = client.tracks.get_artifact_by_stage(track.id, "production")
client.tracks.update_artifact(track.id, entry.id, stage="production", force=True)
```

- Moving into an occupied stage needs `force=True`, which takes the current
  version out of it. Ask the user before you promote to `production`.
- `stage=None` takes a version out of its stage.

## Read

```python
client.tracks.list_stages(track.id)
client.tracks.list_artifacts(track.id, stage="production").items
client.tracks.get_artifact(track.id, entry.id)
```

## Change and remove

```python
from luml_api._types import StageUpsertIn

stages = [
    StageUpsertIn(id=stage.id, name=stage.name)
    for stage in client.tracks.list_stages(track.id)
]
client.tracks.update(track.id, stages=[*stages, StageUpsertIn(name="canary")])
client.tracks.remove_artifact(track.id, entry.id)
client.tracks.delete(track.id)
```

`stages` is the whole list: a stage that is left out is deleted, and the call
fails with `ConflictError` when a version sits in it. So pass every current
stage with its `id`. A `StageUpsertIn` with an `id` keeps or renames that
stage; without one it adds a stage.
Ask before removing versions or deleting a track.

## Skills of the organization

A skill is a track of skill artifacts that belongs to the organization, not to
an orbit. Build each version with the SDK (`python -m luml pack-skill <folder>`)
and add it with `client.skills`. Only organization owners and admins manage
skills. Before the first skill, an admin chooses the bucket for skills once,
in the web app or with `client.skills.choose_bucket(bucket_secret_id)`.

```python
skill = client.skills.upload("feature-review.luml")
version = client.skills.upload_version(skill.id, "feature-review.luml")
client.skills.set_version_stage(skill.id, version.id, "Staging")
client.skills.list_versions(skill.id)
client.skills.download(skill.id, version.id, file_path="feature-review.luml")
```

- The skill's name and description come from its `SKILL.md`. A new version
  must have the same name.
- A new skill has the stages Production and Staging. Moving a version into a
  stage takes it out of the version it was on.

Give a skill to an agent: it follows a stage, and moves when the stage moves,
or is pinned to a version. Without a choice it follows Production when a
version has it, else it is pinned to the latest version.

```python
from luml_api._types import AgentSkillIn

client.skills.give(agent_id, [AgentSkillIn(skill_id=skill.id)])
client.skills.change_agent_skill(agent_id, skill.id, version_id=version.id)
client.skills.list_agent_skills(agent_id)
client.skills.take(agent_id, skill.id)
```

- Only an agent that declared skills when it paired can be given one, and a
  retired agent's skills cannot change.
- `client.skills.update(skill.id, agents=[...])` sets every agent of a skill at
  once, as Skill settings does; an agent left out loses the skill.
- A version an active agent is pinned to cannot be deleted
  (`client.skills.delete_versions`). Deleting a skill takes it from every agent.
  Ask the user before either.
