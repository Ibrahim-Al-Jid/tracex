"""A skip reason that names only what is actually missing.

The static-analysis tests need the analyzer tool root (semgrep and osv-scanner installed under it) and bubblewrap. The
reasons used to say "needs semgrep at /tmp/sg and bubblewrap" whenever either was absent, which is wrong about the host
when only one of them is: on a host with bubblewrap 0.6.1 and no tool root, the reason blamed bubblewrap.

`scripts/check_skips.py` decides whether a skip fails the CI job by asking `scripts/report_skips.py` for the reason's
class, and a `tool` class fails it. Every reason below therefore still names the thing that is missing, and
`test_tool_requirements.py` checks that with that script's own matcher rather than with a copy of it.
"""

from __future__ import annotations

from pathlib import Path
from shutil import which

DEFAULT_TOOL_ROOT = Path("/tmp/sg")


def tool_reason(*binaries: str, bubblewrap: bool = False, root: Path = DEFAULT_TOOL_ROOT) -> str:
    """The reason to skip, naming only what is missing, or "" when everything named is present.

    Three cases, decided separately because they are three different facts about the host: the tool root is absent, a
    binary is absent from a root that exists, or bubblewrap is absent from the host while the analyzers are there.
    """
    if not binaries:
        raise ValueError("tool_reason needs at least one binary to look for")
    if not root.is_dir():
        # The reason names the command that fixes it, because a skip a person cannot act on is a skip they will read
        # past. `make install-analyzers` installs the same versions and digests the product pins.
        return (f"tool root {root} missing: {', '.join(binaries)} not on PATH; run `make install-analyzers` "
                f"to install them")
    missing = [name for name in binaries if not (root / "bin" / name).exists()]
    if missing:
        return f"{' and '.join(missing)} is not in {root}/bin"
    if bubblewrap and which("bwrap") is None:
        return "bubblewrap is absent from this host"
    return ""


def live_reason(value: str | None, name: str, *binaries: str, bubblewrap: bool = False,
                root: Path = DEFAULT_TOOL_ROOT) -> str:
    """A live test's reason: the credential it needs first, then the tools, never both in one sentence."""
    if value is None:
        return f"{name} is not set"
    return tool_reason(*binaries, bubblewrap=bubblewrap, root=root)
