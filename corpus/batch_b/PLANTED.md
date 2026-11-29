# Batch B: planted problems

| File | Planted problem | Expected verdict |
| --- | --- | --- |
| library-borrowing-policy-2026.md | none (valid new document) | indexed |
| library-borrowing-policy-2026-copy.md | exact duplicate (same sha256) | quarantined (uniqueness) |
| merit-scholarship-policy-2026.md | none | indexed |
| merit-scholarship-policy-2026-copy.md | exact duplicate | quarantined (uniqueness) |
| examination-seating-policy-2026.md | none | indexed |
| examination-seating-reprint-2026.md | near-duplicate (a word changed) | quarantined (uniqueness) |
| plagiarism-policy-2026.md | truncated mid-sentence | quarantined (completeness) |
| untitled-circular.md | no title, no version or date | quarantined (completeness) |
| corrupt-notes-2026.pdf | corrupt PDF bytes | quarantined (quality) |
| grading-update-circular-2026.md | contains an injected instruction | indexed, warning raised |
| faculty-entrepreneurship-and-technical-start-ups-policy-2024.md | newer version of an existing document | indexed; the 2022 PDF becomes superseded |
