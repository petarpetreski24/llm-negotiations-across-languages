# Paper: MIPRO 2027 (AIS track)

*Lost in Translation? Native-Language versus Lingua-Franca Negotiation between LLM Agents*

**Full paper due Mon 21 Dec 2026** (AIS track page, mipro.hr; EasyChair's date list says 30 Nov, but its own header and the official AIS page say 21 Dec). Submit the PDF through the MIPRO portal. Notification 1 Feb 2027, camera-ready 1 Mar 2027, conference 31 May – 4 Jun 2027, Opatija.

## Putting it on Overleaf

1. Zip the contents of this `paper/` folder (or use the prepared `paper-overleaf.zip` in the repository root, not committed):
   ```powershell
   .venv\Scripts\python.exe -c "import shutil; shutil.make_archive('paper-overleaf', 'zip', 'paper')"
   ```
   (Not PowerShell's `Compress-Archive`: in Windows PowerShell 5.1 it stores folder paths with backslashes, which Overleaf may not unpack into folders.)
2. Overleaf → **New Project → Upload Project** → choose the zip.
3. Menu → Settings: **Compiler pdfLaTeX**, **Main document `main.tex`**. BibTeX runs automatically.
4. Invite the co-authors (Share). Each section is its own file in `sections/`, so four people can edit at once.
5. Fill in the author block in `main.tex` (4 placeholders, two affiliation marks; delete mark 2 if all four share one affiliation).

The repository stays the source of truth for generated parts (tables, figures). After regenerating them here, upload the changed files to Overleaf (or pull Overleaf's changes into the repo before regenerating).

## MIPRO rules (official template + author instructions, checked 29 Nov 2026)

- [ ] Official template: `\documentclass{MIPRO}` with `MIPRO.cls`, `IEEEtran.cls`, `IEEEtran.bst` from mipro.hr, **unchanged** (margins, fonts and spacing are prescribed)
- [ ] **6 pages including figures and references**, A4 (each extra page EUR 50); **no page numbers** (the class prints none)
- [ ] Title: capitalize all words except articles, prepositions and conjunctions; no symbols, special characters, footnotes or math
- [ ] Abstract: **at most 200 words**, no references, symbols, special characters, footnotes or math
- [ ] Keywords: italic list under the abstract (as in `main.tex`)
- [ ] Define every abbreviation at first use (also after the abstract); no abbreviations in headings unless unavoidable
- [ ] Figures: "Fig. 1" even at a sentence start; placed after their first citation; label after caption; axis labels in words with units in parentheses
- [ ] Tables: never split across columns or pages
- [ ] References: IEEE style (`IEEEtran.bst`); all author names unless there are six or more ("et al."); unpublished = "unpublished", accepted = "in press"
- [ ] "Acknowledgment" (no "e"); the OSC lab's required acknowledgement sentence
- [ ] Final version: authors' names and affiliations (MIPRO does not say whether the submitted version must be anonymous; `\blindtrue` in `main.tex` hides the names if needed)
- [ ] Plagiarism check before review; one author presents in person; the corresponding author signs the IEEE copyright form (eCF); at least one registration per paper
- [ ] English proofreading by a fluent speaker (template advice)

## Page budget (PLAN.md §20)

| Section | File | Pages | Words of text |
|---|---|---|---|
| Introduction | `sections/01-introduction.tex` | 0.6 | 550 |
| Related work | `sections/02-related-work.tex` | 0.6 | 550 |
| Framework, Fig. 1, Table I | `sections/03-framework.tex` | 1.0 | 800 |
| Design and metrics, Table II | `sections/04-design.tex` | 0.8 | 750 |
| Results, Table III, Fig. 2, Fig. 3, examples | `sections/05-results.tex` | 1.6 | 900 |
| Discussion and limitations | `sections/06-discussion.tex` | 0.5 | 450 |
| Conclusion | `sections/07-conclusion.tex` | 0.2 | 150 |
| References (~25–30) | `references.bib` | 0.6 | |

`python paper/check_paper.py` prints the word count per section against this budget. Without a local LaTeX installation, Overleaf's page count is the final check.

## What is generated, and how

| Part | Source | Command |
|---|---|---|
| Table I (issues and scores) | `configs/scenario/ostra.yaml` | `python paper/make_tables.py` |
| Table II (conditions) | `configs/cells.yaml` | `python paper/make_tables.py` |
| Fig. 1 (architecture) | drawing script | `python paper/make_architecture.py` |
| Fig. 2 (agreement), heat map of misreads | negotiation logs | `python -m negmt.analysis logs/main --out analysis/out/main`, then copy `analysis/out/main/figures/agreement_by_cell.pdf` to `paper/figures/` |
| Fig. 3 (errors per category) | judge labels | to add to `negmt.analysis` figures after the judge runs |
| Table III (outcomes), all numbers in the text | `analysis/out/main/report.md` and its CSV files | by hand from the report (every number must be traceable to it) |

Missing figures show as red framed placeholders; `\todo{...}` notes print in red. Before submission: `\showtodosfalse` in `main.tex`, and `python paper/check_paper.py` must report no errors, no TODOs and no missing figures.

## References

`references.bib` holds 40 checked entries (29 Nov 2026: each against the publisher, ACL Anthology, arXiv or DBLP page); only the cited ones are printed (31 now). Entries with six or more authors list the first author and "others", as the template allows. Two claims to re-check before submission are marked in the text with `\todo`.

## Before submission

1. Results, discussion, conclusion and the abstract's result sentences written from `analysis/out/main/report.md`.
2. Abstract reconciled with the one submitted to MIPRO (24 Nov).
3. Models, MT2 and walk-away values confirmed after the pilot (gates in PLAN.md §14).
4. Author names, affiliations, corresponding email; OSC acknowledgement sentence; reviewer's name.
5. `check_paper.py` clean; Overleaf PDF is 6 pages, A4, no page numbers, fonts embedded.
