"""Bootstrap the shared environment for an explicitly requested fresh run."""

import sys

from launcher.setup import PYTHON, call, install


def main():
    install()
    call([PYTHON, "-m", "src.run", "fresh", *sys.argv[1:]])


if __name__ == "__main__":
    main()
