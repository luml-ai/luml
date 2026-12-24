from typing import TypedDict

from pydantic import BaseModel, ConfigDict, with_config


@with_config(ConfigDict(extra="forbid"))
class PanelLayout(TypedDict, total=False):
    pinned: list[str]
    hidden: list[str]
    wide: list[str]
    log_scale: list[str]
    added: dict[str, list[str]]


class UpdateLayout(BaseModel):
    # An empty layout overrides a group. Only null removes the override.
    layout: PanelLayout | None


class GroupLayout(BaseModel):
    group_id: str
    group_name: str
    group_layout: PanelLayout | None


class ExperimentLayout(GroupLayout):
    layout: PanelLayout | None
