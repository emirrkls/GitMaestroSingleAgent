from __future__ import annotations

import sys
from pathlib import Path


def _bootstrap_src() -> None:
    src = Path(__file__).resolve().parent.parent / "src"
    src_s = str(src)
    if src_s not in sys.path:
        sys.path.insert(0, src_s)
    for key in list(sys.modules):
        if key == "solo" or key.startswith("solo."):
            del sys.modules[key]


def main() -> int:
    _bootstrap_src()
    from solo.cli import main as cli_main

    return cli_main()


if __name__ == "__main__":
    raise SystemExit(main())
