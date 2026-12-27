"""Writes api/openapi.json from the FastAPI app object, no running server needed.

`make gen-api` runs this, then feeds the file to an OpenAPI -> TypeScript
generator for web/src/api/schema.d.ts.
"""

from __future__ import annotations

import json
from pathlib import Path

from api.main import app


def main() -> None:
    schema = app.openapi()
    out_path = Path(__file__).resolve().parent.parent / "openapi.json"
    out_path.write_text(json.dumps(schema, indent=2) + "\n")
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
