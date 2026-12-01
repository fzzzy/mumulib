"""Print the location of the npm package that ships inside this package.

    npm install --save-dev --install-links vite "$(uv run python -m mumulib.npm)"

The wheel includes mumulib's npm package, at the same version, in the npm/
folder next to this file. make dist copies it there. With it, a project only
needs Vite from the npm registry. npm installs mumulib from the folder that
this command prints. Pages import `mumulib` and vite.config.mts imports
`mumulib/vite-plugin-sfc`, the same as with the registry's package.

The --install-links option makes npm copy the folder into node_modules
instead of linking to it, so npm never writes into the Python environment.
"""

import sys
from pathlib import Path

# make dist copies the npm package here
PACKAGE = Path(__file__).parent / "npm"


def main() -> int:
    if not (PACKAGE / "package.json").is_file():
        print(f"No npm package in {PACKAGE}. Run make dist.", file=sys.stderr)
        return 1
    print(PACKAGE)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
