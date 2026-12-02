from types import SimpleNamespace

from app.signals.falsifier import reviewed_counter_impact


def test_counter_impact_requires_review_of_this_signals_specific_claim(approve_material):
    quote = "Our independent experiment failed to reproduce the claimed effect."
    url = "https://example.org/lab/result"
    review = {"method": "manual-review-v064", "url": url, "basis": "Replication methods and results reviewed",
              "claim": "The independent replication failed.", "quote": quote, "impact": "FALSIFIES", "signal_id": "S-1"}
    article = SimpleNamespace(original_url=url, article_id=7001, clean_content=quote, source_metadata={
        "material_evidence_role": {"role": "ORIGINAL_RESEARCH", "method": "manual-review-v064",
                                   "basis": "Authors report their experiment", "evidence": url},
        "reviewed_direct_claims": [review]})
    assert reviewed_counter_impact(article, "S-1", quote, "FALSIFIES") == "PENDING_REVIEW"
    approve_material(article, "Replication reviewed", claim=review["claim"], quote=quote,
                     role="ORIGINAL_RESEARCH", signal_id="S-1", impact="FALSIFIES")
    assert reviewed_counter_impact(article, "S-1", quote, "FALSIFIES") == "FALSIFIES"
    assert reviewed_counter_impact(article, "S-2", quote, "FALSIFIES") == "PENDING_REVIEW"
    article.clean_content += " New version."
    assert reviewed_counter_impact(article, "S-1", quote, "FALSIFIES") == "PENDING_REVIEW"
