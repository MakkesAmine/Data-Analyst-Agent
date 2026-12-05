"""The prompts: one text file per prompt and version, named <name>.v<N>.txt.

The highest version of each prompt is used, and PROMPT_VERSIONS is recorded with every
evaluation run. The texts are string.Template ($question), because their JSON examples
contain braces. Every value inserted is data placed between tags, never an instruction.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass
from importlib.resources import files

_FILE_NAME = re.compile(r"^(?P<name>[a-z_]+)\.v(?P<version>\d+)\.txt$")


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    template: string.Template

    def render(self, **values: object) -> str:
        """Fill the template; a missing value raises KeyError with its name."""
        return self.template.substitute(values)


def _latest_versions() -> dict[str, int]:
    versions: dict[str, int] = {}
    for entry in files(__name__).iterdir():
        match = _FILE_NAME.match(entry.name)
        if match:
            name, version = match["name"], int(match["version"])
            versions[name] = max(version, versions.get(name, 0))
    return dict(sorted(versions.items()))


PROMPT_VERSIONS: dict[str, int] = _latest_versions()


def load_prompt(name: str) -> Prompt:
    if name not in PROMPT_VERSIONS:
        known = ", ".join(PROMPT_VERSIONS)
        raise KeyError(f"unknown prompt {name!r}; known prompts: {known}")
    version = PROMPT_VERSIONS[name]
    text = files(__name__).joinpath(f"{name}.v{version}.txt").read_text(encoding="utf-8")
    return Prompt(name, version, string.Template(text))
