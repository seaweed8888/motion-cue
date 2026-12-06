"""Open the USB presentation dashboard on Windows."""
import sys
from monitoring.dashboard import main

if __name__ == "__main__":
    sys.exit(main(["--serial", "auto", *sys.argv[1:]]))
