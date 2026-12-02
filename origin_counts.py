"""Count, for the benchmark SDKs, where a DOJ-listed country appears in the registry.

For each SDK in bench/sdks.toml:
  anywhere: a country fact (any entity, date, confidence or source) names a country on the DOJ
            list (28 CFR 202.601);
  status:   a default owner-chain rule (sdklens.core.ownership) picks such a country from
            counting facts, which is what makes the origin report's status "on a chosen list".
Prints the registry version, the two counts, and the SDKs in `anywhere` but not in `status`,
with the kinds of facts that hold the country there.

  .venv/bin/python bench/origin_counts.py
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from sdklens.core.ownership import COUNTRIES, DEFAULT_RULES, counts, ownership
from sdklens.registry.loader import load
from sdklens.registry.schema import COUNTRY_FIELDS

LIST_ID = "doj_28cfr202_601"


def main() -> None:
    registry = load()
    listed = set(next(c for c in registry.country_lists if c.id == LIST_ID).countries)
    ids = [s["id"] for s in tomllib.loads(
        (Path(__file__).parent / "sdks.toml").read_text())["sdk"]]  # fmt: skip
    by_id = {s.id: s for s in registry.sdks}
    anywhere, status, other = [], [], {}
    for sdk_id in ids:
        sdk = by_id[sdk_id]
        hits = [f for f in sdk.facts if f.field in COUNTRY_FIELDS and f.value in listed]
        if not hits:
            continue
        anywhere.append(sdk_id)
        owned = ownership(sdk)
        if not sdk.owner_unknown and any(
            r.rule.id in DEFAULT_RULES and r.state == COUNTRIES and listed & set(r.countries)
            for r in owned.rules
        ):
            status.append(sdk_id)
            continue
        kinds = set()
        for f in hits:
            entity = owned.entity_of(f)
            if f.historical:
                kinds.add("historical")
            elif not counts(f):
                kinds.add(f"not counting ({f.source_type.value}, {f.confidence.value})")
            elif entity is None or not entity.roles:
                kinds.add("entity outside the owner chain")
            else:
                kinds.add("other")
        other[sdk_id] = sorted(kinds)
    print(f"registry {registry.version} ({registry.content_hash[:19]})")
    print(f"benchmark SDKs: {len(ids)}")
    print(f"DOJ-listed country anywhere in facts: {len(anywhere)}")
    print(f"DOJ-listed country sets the status: {len(status)}")
    for sdk_id, kinds in other.items():
        print(f"  not setting status: {sdk_id}: {'; '.join(kinds)}")


if __name__ == "__main__":
    main()
