"""`GazetteerEntry` has no fake of its own (nothing in `contracts.interfaces`
produces one; Phase B's real `Geocoder` is the first code to build one from
a DB row). This proves the model itself at least parses real fixture rows
correctly, so that first real usage isn't also the first time the model is
exercised at all.
"""

from __future__ import annotations

import csv
from pathlib import Path
from uuid import uuid4

from contracts.models import GazetteerEntry

FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "gazetteer_gujarat.csv"


def _load_rows() -> list[GazetteerEntry]:
    entries = []
    with FIXTURE_PATH.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            aliases = [a for a in row["aliases"].split(";") if a] if row["aliases"] else []
            entries.append(
                GazetteerEntry(
                    id=uuid4(),
                    name=row["name"],
                    name_hi=row["name_hi"] or None,
                    name_gu=row["name_gu"] or None,
                    aliases=aliases,
                    kind=row["kind"],  # type: ignore[arg-type]
                    district=row["district"] or None,
                    lat=float(row["lat"]),
                    lon=float(row["lon"]),
                )
            )
    return entries


def test_gazetteer_csv_parses_as_valid_entries() -> None:
    entries = _load_rows()
    assert len(entries) == 53
    assert all(isinstance(e, GazetteerEntry) for e in entries)


def test_gazetteer_has_every_district() -> None:
    entries = _load_rows()
    districts = {e.name for e in entries if e.kind == "district"}
    assert len(districts) == 33


def test_gazetteer_entries_have_valid_coordinates() -> None:
    entries = _load_rows()
    assert all(-90 <= e.lat <= 90 for e in entries)
    assert all(-180 <= e.lon <= 180 for e in entries)
