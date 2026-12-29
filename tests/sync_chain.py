"""Exercise the sync branch of the offline production fixture."""
from narration import main
from pathlib import Path
import tempfile

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        main(Path(folder), sync=True)
