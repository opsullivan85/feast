"""Fetch a recipe page (or read a saved one) and read it with recipe-scrapers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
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

                scraper = SchemaScraperFactory.generate(html, url)
            else:
                scraper = scrape_html(html, org_url=url, supported_only=False)
            title = scraper.title()
            ingredients = list(scraper.ingredients())
            instructions = [i for i in scraper.instructions().split("\n") if i.strip()]
            servings = parse_servings(scraper.yields())
            if ingredients and instructions:
                break
        except Exception as e:  # recipe-scrapers raises assorted exception types
            errors.append(f"{type(e).__name__}: {e}")
    if not (ingredients and instructions):
        raise ProblemError(f"no recipe found at {url} ({'; '.join(errors) or 'empty result'})")
    return RawRecipe(
        title=title,
        ingredients=ingredients,
        instructions=instructions,
        source=url,
        servings=servings,
        site=_try(lambda: scraper.site_name()),
        author=_try(lambda: scraper.author()),
        category=_try(lambda: scraper.category()),
        cuisine=_try(lambda: scraper.cuisine()),
        keywords=_try(lambda: scraper.keywords()),
        diets=_try(lambda: scraper.dietary_restrictions()),
        retrieved_at=datetime.now(UTC).replace(microsecond=0).isoformat(),
    )


def _try(get: Callable[[], str | None]) -> str | None:
    try:
        return get() or None
    except Exception:  # optional metadata: sites vary in what they provide
        return None
