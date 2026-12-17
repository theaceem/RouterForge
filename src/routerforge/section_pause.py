"""Forkop section pauses; deadlines and restoration live on the router."""
from dataclasses import dataclass
import re

from .devices import PRELUDE
from .errors import StageError
from .i18n import t
from .settings import DATA
from .util import sh_quote


@dataclass(frozen=True)
class Section:
    name: str
    label: str
    action: str
    enabled: bool
    deadline: int | None


def _source(file):
    return (DATA / "scripts" / file).read_text(encoding="utf-8")


def _tool_command(args):
    return 'sh "$R/usr/lib/routerforge-section-pause" ' + " ".join(map(sh_quote, args)) + "\n"


def _checked(tr, script, timeout=120):
    code, out = tr.run(PRELUDE + script, timeout=timeout)
    if code != 0 or "RF_OK" not in out.splitlines():
        for key in ("ROLLBACK_FAILED", "APPLY_FAILED", "NO_SECTION", "BUSY", "PENDING", "DISABLED", "CLOCK", "DEPENDENT"):
            if f"RF_{key}" in out.splitlines():
                raise StageError(t("pause." + key.lower()))
        raise StageError(t("pause.failed"))
    return out


def list_sections(tr):
    out = _checked(tr, "sh -s list <<'RF_PAUSE_WORKER'\n" + _source("section-pause.sh")
                   + "RF_PAUSE_WORKER\n", timeout=30)
    sections = []
    for line in out.splitlines():
        if line.startswith("RF_SECTION|"):
            _, name, label, action, enabled, deadline = line.split("|")
            sections.append(Section(name, label.strip() or name, action.strip(), enabled not in ("0", "false", "no", "off"),
                                    int(deadline) if deadline.isdecimal() else None))
    return sections


def change_section(tr, name, seconds):
    """None resumes; zero pauses until manual resume; otherwise seconds."""
    if not re.fullmatch(r"[a-zA-Z0-9_]+", name):
        raise ValueError("Invalid section name")
    if seconds is None:
        _checked(tr, _tool_command(("resume", name)))
        return
    if type(seconds) is not int or seconds not in (0, 3600, 18000):
        raise ValueError("Invalid pause duration")
    # Install/update the small managed worker; start it before any timed change.
    body = 'set -e\numask 077\n'
    for filename, destination in (("section-pause.sh", "/usr/lib/routerforge-section-pause"),
                                  ("section-pause.init", "/etc/init.d/routerforge_section_pause")):
        body += (f'tmp=$(mktemp "$R{destination}.XXXXXX")\n'
                 'trap \'rm -f "$tmp"\' EXIT\n'
                 'cat > "$tmp" <<\'RF_PAUSE_FILE\'\n' + _source(filename) + 'RF_PAUSE_FILE\n'
                 f'chmod 755 "$tmp"\nmv -f "$tmp" "$R{destination}"\n')
    if seconds:
        body += (r'''rf_init() { sh "$R/etc/rc.common" "$R/etc/init.d/routerforge_section_pause" "$@"; }
rf_init enable
if ! rf_init running; then rf_init start; fi
n=0
until rf_init running; do
    [ "$n" -lt 5 ] || exit 1
    n=$((n + 1))
    sleep 1
done
''')
    _checked(tr, body + _tool_command(("pause", name, str(seconds))))
