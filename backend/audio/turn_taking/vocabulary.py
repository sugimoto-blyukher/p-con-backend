import logging
import tomllib
from pathlib import Path

logger = logging.getLogger(__name__)
DEFAULT_VOCABULARY_PATH = Path(__file__).with_suffix(".toml")
REQUIRED_CATEGORIES = (
    "final_particle_surfaces",
    "colloquial_final_particle_surfaces",
    "question_particles",
    "interrogative_words",
    "clause_conjunction_surfaces",
    "backchannel_surfaces",
    "backchannel_normalized",
    "filler_surfaces",
    "filler_normalized",
)


def load_vocabulary(
    path: Path = DEFAULT_VOCABULARY_PATH,
) -> dict[str, frozenset[str]]:
    try:
        with path.open("rb") as source:
            data = tomllib.load(source)
        categories = data.get("vocabulary")
        if not isinstance(categories, dict):
            raise ValueError("[vocabulary] table is required")

        unknown_tables = data.keys() - {"vocabulary"}
        if unknown_tables:
            raise ValueError(f"Unknown top-level keys: {sorted(unknown_tables)}")
        unknown_categories = categories.keys() - set(REQUIRED_CATEGORIES)
        if unknown_categories:
            raise ValueError(
                f"Unknown vocabulary categories: {sorted(unknown_categories)}"
            )

        vocabulary: dict[str, frozenset[str]] = {}
        for category in REQUIRED_CATEGORIES:
            if category not in categories:
                raise ValueError(f"vocabulary.{category} is required")
            terms = categories[category]
            if not isinstance(terms, list) or any(
                not isinstance(term, str) or not term.strip() for term in terms
            ):
                raise ValueError(
                    f"vocabulary.{category} must be an array of nonblank strings"
                )
            if any(term != term.strip() for term in terms):
                raise ValueError(
                    f"vocabulary.{category} contains surrounding whitespace"
                )
            unique_terms = frozenset(terms)
            if len(unique_terms) != len(terms):
                raise ValueError(f"vocabulary.{category} contains duplicate terms")
            vocabulary[category] = unique_terms
        return vocabulary
    except (OSError, ValueError) as exc:
        logger.error("Failed to load vocabulary from %s: %s", path, exc)
        raise
