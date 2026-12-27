"""`eval/labelling` isn't part of the uv workspace (see docs/CONTRACTS.md: only
`contracts`/`api`/`worker`/`agents` are real importable packages), so its
scripts aren't installed anywhere on `sys.path`. Insert the parent directory
once here so test modules can do a plain `import sample` / `import agreement`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
