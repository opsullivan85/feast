import os
from pathlib import Path

# Hand-written reference dishes for tests; library/imported/ is per-user and may be empty.
os.environ["FEAST_LIBRARY"] = str(Path(__file__).parent / "fixtures" / "library")
os.environ["FEAST_DEFAULTS"] = str(Path(__file__).parent / "fixtures" / "feast.yaml")
