"""Check the ProGuard/R8 rules that libraries ship, before R8 reads them.

R8 rules are not only keep rules: `-printseeds FILE` writes a file, `-include FILE` and `@FILE`
read one. A library's rules come from the network, so only the options below pass; any other
option stops the build. The list is what the pinned SDKs use. None of these takes a file name.
"""

from __future__ import annotations

import re
from pathlib import Path

from common import BenchError

ALLOWED = frozenset(
    """
    adaptresourcefilenames assumenosideeffects assumevalues dontnote
    dontskipnonpubliclibraryclasses dontwarn if ignorewarnings keep keepattributes
    keepclasseswithmembernames keepclasseswithmembers keepclassmembernames keepclassmembers
    keepnames keeppackagenames shrinkunusedprotofields verbose
    """.split()
)
# Parts of class names that follow a dash (`Foo$-CC`, `package-info`); they are not options.
NAME_PARTS = frozenset({"CC", "info"})


def checked(text: str, source: str) -> str:
    """The rules without comments; BenchError when one could reach a file."""
    text = re.sub(r"#[^\r\n]*", "", text.removeprefix("\ufeff"))
    for m in re.finditer(r"-([A-Za-z]*)", text):
        word = m.group(1)
        inside_name = m.start() > 0 and re.match(r"[\w$.]", text[m.start() - 1])
        if word not in ALLOWED and not (inside_name and word in NAME_PARTS):
            raise BenchError(f"{source}: rule option not allowed: -{word}")
    # `@name` is an annotation, but R8 reads `@path` as an include. Names without a separator
    # could only name a file next to the rules, and write_rules() puts nothing else there.
    for m in re.finditer(r"@([^\s;{}(),]*)", text):
        if not re.fullmatch(r"[\w.$*?]+", m.group(1)):
            raise BenchError(f"{source}: not an annotation name: @{m.group(1)}")
    return text


def write_rules(folder: Path, rules: list[tuple[str, str]]) -> list[Path]:
    """Write checked (source, text) rules into a folder that holds nothing else."""
    folder.mkdir()
    out = []
    for i, (source, text) in enumerate(rules):
        p = folder / f"{i:04d}.pro"
        p.write_text(checked(text, source), encoding="utf-8")
        out.append(p)
    return out
