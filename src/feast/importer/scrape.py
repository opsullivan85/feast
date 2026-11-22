"""Fetch a recipe page (or read a saved one) and read it with recipe-scrapers."""

from __future__ import annotations

from pathlib import Path

from feast.importer.convert import RawRecipe, parse_servings
from feast.spec.errors import ProblemError

USER_AGENT = "feast-recipe-import/0.1 (personal, non-commercial use)"


def fetch_recipe(url: str, html_file: Path | None = None) -> RawRecipe:
    """Read a recipe from ``url`` (or from ``html_file``, saved from that page)."""
    from recipe_scrapers import scrape_html

    if html_file is not None:
        html = html_file.read_text(errors="replace")
    else:
        import requests

        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
            resp.raise_for_status()
        except requests.RequestException as e:
            raise ProblemError(f"could not fetch {url}: {e}") from e
        html = resp.text
    # The site-specific scraper first; if its page layout has drifted, the generic
    # schema.org reader usually still works.
    errors: list[str] = []
    title, ingredients, instructions, servings = "", [], [], None
    for generic in (False, True):
        try:
            if generic:
                from recipe_scrapers._factory import SchemaScraperFactory

                s = SchemaScraperFactory.generate(html, url)
            else:
                s = scrape_html(html, org_url=url, supported_only=False)
            title = s.title()
            ingredients = list(s.ingredients())
            instructions = [i for i in s.instructions().split("\n") if i.strip()]
            servings = parse_servings(s.yields())
            if ingredients and instructions:
                break
        except Exception as e:  # recipe-scrapers raises assorted exception types
            errors.append(f"{type(e).__name__}: {e}")
    if not (ingredients and instructions):
        raise ProblemError(f"no recipe found at {url} ({'; '.join(errors) or 'empty result'})")
    if not ingredients or not instructions:
        raise ProblemError(f"{url}: page has no ingredient or instruction list")
    return RawRecipe(
        title=title,
        ingredients=ingredients,
        instructions=instructions,
        source=url,
        servings=servings,
    )
