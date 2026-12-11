"""Parse UCI export syntax and turn it into `uci` commands.

Why templates: the option names of Forkop/Podkop change between versions. Instead of hard-coding
them, the VPN setup is a text template in `uci export` format with placeholders, which can be
regenerated from any hand-configured router (`routerforge probe --export-template`) - no code change."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..util import sh_quote


@dataclass
class UciSection:
    type: str
    name: str = ""                     # empty = anonymous
    items: list = field(default_factory=list)   # (kind 'option'|'list', key, value)


def _tokens(text: str):
    """Yield statements as lists of words; quotes may span lines; # starts a comment."""
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            return
        if text[i] == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        words = []
        while i < n and text[i] != "\n":
            if text[i] in " \t\r":
                i += 1
                continue
            if text[i] in "'\"":
                q, j = text[i], i + 1
                buf = []
                while j < n and text[j] != q:
                    buf.append(text[j])
                    j += 1
                words.append("".join(buf))
                i = j + 1
            else:
                j = i
                while j < n and text[j] not in " \t\r\n":
                    j += 1
                words.append(text[i:j])
                i = j
        if words:
            yield words


def parse_uci(text: str) -> list:
    sections, cur = [], None
    for w in _tokens(text):
        head = w[0]
        if head == "package":
            continue
        if head == "config" and len(w) >= 2:
            cur = UciSection(w[1], w[2] if len(w) > 2 else "")
            sections.append(cur)
        elif head in ("option", "list") and cur is not None and len(w) >= 3:
            cur.items.append((head, w[1], w[2]))
    return sections


def template_status(text: str) -> str:
    m = re.search(r"^#\s*status:\s*(\w+)", text, re.M | re.I)
    return (m.group(1).lower() if m else "draft")


PLACEHOLDER_RE = re.compile(r"@@[A-Z_]+@@")


def render(sections: list, subs: dict, lists: dict | None = None) -> list:
    """Substitute placeholders. `lists` maps placeholder -> list of values; a `list` item whose whole
    value is such a placeholder expands into one entry per value."""
    lists = lists or {}
    out = []
    for s in sections:
        ns = UciSection(s.type, s.name)
        for kind, key, val in s.items:
            if kind == "list" and val in lists:
                ns.items += [("list", key, v) for v in lists[val]]
                continue
            for ph, rep in subs.items():
                val = val.replace(ph, rep)
            ns.items.append((kind, key, val))
        out.append(ns)
    unresolved = {m for s in out for _, _, v in s.items for m in PLACEHOLDER_RE.findall(v)}
    if unresolved:
        raise ValueError("unresolved placeholders: " + ", ".join(sorted(unresolved)))
    return out


def to_script(package: str, sections: list, merge: tuple = ()) -> str:
    """Idempotent commands. Every named section is deleted and recreated, except sections whose
    NAME is in `merge` (e.g. the package-wide 'settings'): those keep their other options and only
    the options listed in the template are set."""
    lines = []
    for s in sections:
        if not s.name:
            raise ValueError("templates must use named sections (config <type> '<name>')")
        ref = f"{package}.{s.name}"
        merging = s.name in merge
        if merging:
            lines.append(f"uci -q get {ref} >/dev/null 2>&1 || uci set {ref}={sh_quote(s.type)}")
        else:
            lines.append(f"uci -q delete {ref}")
            lines.append(f"uci set {ref}={sh_quote(s.type)}")
        cleared = set()
        for kind, key, val in s.items:
            if kind == "option":
                lines.append(f"uci set {ref}.{key}={sh_quote(val)}")
            else:
                if merging and key not in cleared:
                    lines.append(f"uci -q delete {ref}.{key}")
                    cleared.add(key)
                lines.append(f"uci add_list {ref}.{key}={sh_quote(val)}")
    return "\n".join(lines) + "\n"


def expected_readback(package: str, sections: list) -> dict:
    """{'<section>.<option>': expected value as `uci get` prints it} for hash verification."""
    exp = {}
    for s in sections:
        lists = {}
        for kind, key, val in s.items:
            if kind == "option":
                exp[f"{s.name}.{key}"] = val
            else:
                lists.setdefault(key, []).append(val)
        for key, vals in lists.items():
            exp[f"{s.name}.{key}"] = " ".join(vals)
    return exp
