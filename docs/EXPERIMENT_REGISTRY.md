# Experiments and rollback

src.experiments.register creates a fresh UUID directory with experiment.json. It records the Git base, Python source digests, dependency versions, input names and hashes, dataset ID, experiment settings, seed, dates, hypothesis, artifact checksum and conclusion. The daily comparison retains predictions and fit audits. The separately frozen logistic candidate retains its own fitted pipeline. Null metrics or periods indicate an unscored fit.

Use `make experiment ARCHIVE=... CONTEXT=... VIX=...` to generate a new comparison. Use `make train PRICES=...` to create an experimental fit. Check the manifest and trusted local origin before `make select ID=...`. That command verifies the artifact and key feature files, writes a selection history and switches only the shadow pointer. Re-selecting an older compatible ID rolls it back without deleting decisions. A stale code digest requires review and the matching source revision. A checksum cannot make an untrusted pickle safe.

The vocabulary includes EXPERIMENTAL, SHADOW, VALIDATED, PAPER_TRADING, REJECTED and ARCHIVED. Only explicit shadow selection is automated. Record human review and rejection or archival decisions separately. No promotion workflow is triggered by a reported score. Historical optimization runs retain their original formats. Private state is ignored by Git.
