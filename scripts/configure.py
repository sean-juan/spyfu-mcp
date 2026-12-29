"""Same as the `spyfu-mcp-setup` command, for running from a copy of this repository.

    python scripts/configure.py --target local

Needs only Python 3.9 or newer; nothing has to be installed first.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from spyfu_mcp.configure import main  # noqa: E402

if __name__ == "__main__":
    main()
