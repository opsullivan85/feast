# feast

Declarative kitchen scheduler (OR-Tools CP-SAT). See README.md.

- Make a meal from a request: use the `feast-meal` skill (or the `meal-builder` agent).
- Commands: `uv run feast search|show|import|tune|check|solve|shopping|lineage|sync|tui`.
- Defaults (kitchen, cooks, times): `feast.yaml`. Dishes: `library/` (see library/README.md).
- Imported recipes (`library/imported/`) are git-ignored. Tracked: `library/overrides/dishes/`
  (lineage + tuning), `library/kitchens/`, `library/chefs/`, `meals/`.
- Checks before committing: `uv run ruff check . && uv run ruff format --check . &&
  uv run mypy src && uv run pytest -q` (about 2 minutes).
