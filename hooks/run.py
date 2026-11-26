"""Hook launcher: runs Caught from the plugin folder without installing the package."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from caught.hook import main  # noqa: E402

sys.exit(main())
