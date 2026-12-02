from types import SimpleNamespace

from app.material_evidence import classify_material
from app.processing.extract import from_summary_only, from_webpage
from app.processing.readability import is_template_only


CONTROLS = ("Text size\nA-\nA+\nTheme color\nColor blind mode\nNight reading mode\nBack\n"
                "Last updated on: Tuesday 24 February 2026\nTotal visitors 1622\nReset Password\n"
                "You don’t have an account yet?\nAdd a Comment\nThank you for your feedback")


def test_controls_are_not_an_article():
    controls = CONTROLS
    assert is_template_only(controls)
    assert not from_summary_only(controls).content
    html = "<article>" + controls.replace("\n", "<br/>") + "</article>"
    assert not from_webpage("https://example.org/release", html).content
    assert not is_template_only(controls + "\nThe bank cut its rate.")
    assert from_summary_only("The bank cut its rate.").content == "The bank cut its rate."


def test_short_release_can_replace_a_longer_template(db):
    from sqlalchemy import text
    from app.db import session_scope
    from app.models import Article
    from app.registry.fulltext_backfill import backfill_round, enqueue

    url = "https://example.org/releases/rate-decision"
    release = ("The bank voted to reduce the policy rate by a quarter point. "
               "The decision applies from the first business day of next month.")
    with session_scope() as s:
        old = Article(original_title="Rate decision", original_url=url, clean_content=CONTROLS,
                      content_grade="METADATA", extraction_status="failed")
        s.add(old)
        s.flush()
        aid = old.article_id
        enqueue(s, article_id=aid, url=url, grade=old.content_grade)
    backfill_round(lambda _: f"<article><p>{release}</p></article>", 1, article_ids=[aid])
    with session_scope() as s:
        article = s.get(Article, aid)
        assert article.content_grade == "PARTIAL" and article.clean_content == release
        assert s.execute(text("SELECT old_content FROM article_content_versions WHERE article_id=:aid "
                              "ORDER BY version_no DESC LIMIT 1"), {"aid": aid}).scalar() == CONTROLS


def test_zenodo_requires_a_deposit_with_data():
    article = SimpleNamespace(original_url="https://zenodo.org/records/42", pub_id="P053fcf3eae",
                              discovery_method="SUBSCRIPTION", clean_content="This book develops a theory.",
                              source_metadata={"doi":"10.5281/zenodo.42","resource_type":"Dataset"})
    assert classify_material(article)["role"] == "UNKNOWN"
    article.clean_content = "Data and code for the paper."
    assert classify_material(article)["role"] == "PRIMARY_RECORD"
    article.clean_content = ""
    article.source_metadata["zenodo_files"] = ["observations.csv"]
    assert classify_material(article)["role"] == "PRIMARY_RECORD"
    article.discovery_method = "EVENT_SEARCH"
    assert classify_material(article)["role"] == "UNKNOWN"
