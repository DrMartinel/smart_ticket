# ADR-0085: A tag description is better only when it tags more tickets correctly

**Status:** Accepted (2026-12-28), by the owner
**Date:** 2026-12-28
**Extends:** ADR-0049 (categories as rows), ADR-0080 (one question chooses the category)
**Touches:** core-api `apps/categories`; ai-engine `classify_category/optimizer.py`; the console's Tags page

## Context

Eval & Improve called a suggestion improved when its selection score rose, and that score counts the classifier's
confidence. On 2026-12-23 two `platform` runs were marked improved with every `platform` ticket still wrong. Runs also
scored as few as one ticket, and read tags the classifier replaced by ADR-0080 had given. A person could not test their
own wording without saving it, and a tag whose first description was good had no clear way to go live.

## Decision

1. **Improved means the suggestion fixes more held-back tickets than it breaks**, and gets no fewer categories right. A
   ticket is right when its category and its extra tags all are. The selection score still picks between candidates.
   Only an improved suggestion can be applied, by a person or by the hourly auto-fix.
2. **A run needs enough tickets** (`tag_tuning` in `thresholds.yaml`). A person's run fills a gap with made-up tickets; the
   hourly one stops. AI tags from the faulty period are left out unless a person confirmed them, and sample tickets count.
3. **A person can test a wording without saving it.** The test reuses the tag's last test tickets, so two wordings are
   compared on the same ones. It never counts as a passed evaluation and can't be applied.
4. **A tag is ready when the newest run that scored its current description passed.** Made-up tickets count, and the page says
   so. "Go live" is its own step.
5. **A tag can't go live without an owning team.** Going live without a passed evaluation stays allowed, with a warning.

## Consequences

- Made-up tickets are written from the current description, so they favour it. In R&D there are no others; a real rollout
  should ask again whether a pass on them is enough.
- Changing a description makes the tag not ready until it is evaluated again.
- A run keeps up to `max_wording_cases` masked tickets. The API shows only those the reader may read.

## Alternatives considered

- **Test only on tags a person confirmed.** Almost none exist, so no tag could be tuned during R&D.
- **Block going live until an evaluation passes.** The owner keeps that choice; the page warns instead.
