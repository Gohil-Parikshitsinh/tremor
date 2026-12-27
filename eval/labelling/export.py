"""`make label-export SAMPLE=v1` — writes
`eval/labelling/exports/<sample>-<date>.jsonl` (or `.csv` with `--format csv`).

This is a thin HTTP client for `GET /v1/labels/export`, not a second
implementation of the export logic: the API route
(`api/src/api/routers/labels.py` / `api/src/api/services/labels.py`) is the
single place that decides which fields are exported and that an author field
is never among them. Calling it here just means a labeller doesn't need to
`curl` by hand.

Exports are **git-ignored** (`eval/labelling/exports/` — never commit one:
real collected post text may be in there; see `eval/labelling/README.md`).
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_API_BASE_URL = "http://localhost:8000"
DEFAULT_EXPORTS_DIR = "eval/labelling/exports"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", default=None, help="export only this sample's labels")
    parser.add_argument("--format", choices=("jsonl", "csv"), default="jsonl")
    parser.add_argument("--api-base-url", default=DEFAULT_API_BASE_URL)
    parser.add_argument("--exports-dir", default=DEFAULT_EXPORTS_DIR)
    return parser


def _build_url(*, api_base_url: str, format: str, sample: str | None) -> str:
    url = f"{api_base_url}/v1/labels/export?format={format}"
    if sample is not None:
        url += f"&sample={sample}"
    return url


def run(args: argparse.Namespace) -> int:
    url = _build_url(api_base_url=args.api_base_url, format=args.format, sample=args.sample)
    date = datetime.now(UTC).strftime("%Y%m%d")
    sample_part = args.sample or "all"
    out_dir = Path(args.exports_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{sample_part}-{date}.{args.format}"

    try:
        with urlopen(Request(url), timeout=30) as response:  # noqa: S310 (local API, not user input)
            out_path.write_bytes(response.read())
    except HTTPError as exc:
        body = exc.read().decode(errors="replace")
        print(f"export failed: HTTP {exc.code} from {url}: {body}", file=sys.stderr)
        return 1
    except URLError as exc:
        print(
            f"export failed: couldn't reach {url} ({exc.reason}). Is `make up` running?",
            file=sys.stderr,
        )
        return 1

    print(f"wrote {out_path}")
    return 0


def main() -> None:
    args = build_arg_parser().parse_args()
    raise SystemExit(run(args))


if __name__ == "__main__":
    main()
