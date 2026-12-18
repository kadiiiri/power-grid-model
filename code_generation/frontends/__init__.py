# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontends: read a schema language and turn it into the tool-agnostic SchemaModel (see meta_data.py).

A frontend may also drive the schema tool's own code generators ("native" generation, e.g. protoc --java_out).
Those outputs are a by-product: the files that power-grid-model itself consumes always come from the templates.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from meta_data import SchemaModel


@dataclass(frozen=True)
class Frontend:
    name: str
    description: str
    load: Callable[[], SchemaModel]
    # languages the schema tool can generate code for by itself, and how to do so
    native_languages: tuple[str, ...] = field(default_factory=tuple)
    generate_native: Callable[[list[str], Path], None] | None = None


def _frontends() -> dict[str, Frontend]:
    # imported lazily, so that the dependencies of one frontend are not needed to run another
    from frontends import flatbuffers_frontend  # noqa: PLC0415

    return {frontend.name: frontend for frontend in (flatbuffers_frontend.FRONTEND,)}


DEFAULT_FRONTEND = "flatbuffers"


def get_frontend(name: str) -> Frontend:
    frontends = _frontends()
    if name not in frontends:
        raise ValueError(f"Unknown frontend '{name}', choose from {sorted(frontends)}")
    return frontends[name]


def frontend_names() -> list[str]:
    return sorted(_frontends())
