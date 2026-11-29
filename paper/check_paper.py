"""Check the paper without a LaTeX compiler: citations, references, inputs, MIPRO rules, length.

    python paper/check_paper.py            (exit code 1 on errors; warnings and TODOs are listed)

Checks: every \\cite key is in references.bib; every \\ref has a \\label; every \\input file exists;
braces balance in each file; the abstract has at most 200 words and no citations, math, footnotes or
special characters (MIPRO template rule); bibliography entries follow MIPRO's author rule (all names
unless six or more); words per section against the page budget; TODOs left.
Overleaf still has the final say: compile there and check the page count (6 pages, A4).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PAPER = Path(__file__).resolve().parent
BUDGET = {  # words of running text per section (PLAN.md section 20; ~1,000 words per page of text)
    "01-introduction": 550, "02-related-work": 550, "03-framework": 800, "04-design": 750,
    "05-results": 900, "06-discussion": 450, "07-conclusion": 150,
}
ABSTRACT_MAX = 200


def strip_comments(tex: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", tex)


def words(tex: str) -> int:
    t = strip_comments(tex)
    t = re.sub(r"\\begin\{(table|figure)\*?\}.*?\\end\{\1\*?\}", " ", t, flags=re.S)  # floats count separately
    t = re.sub(r"\\todo\{[^{}]*(\{[^{}]*\}[^{}]*)*\}", " ", t)
    t = re.sub(r"\\(cite|ref|label|input)\{[^}]*\}", " ", t)
    t = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", t)
    t = re.sub(r"[{}$~]", " ", t)
    return len([w for w in t.split() if re.search(r"[A-Za-z0-9]", w)])


def bib_entries(bib: str) -> dict[str, str]:
    out = {}
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", bib):
        out[m.group(2)] = m.group(1)
    return out


def bib_authors(bib: str) -> dict[str, list[str]]:
    out = {}
    for m in re.finditer(r"@\w+\s*\{\s*([^,\s]+)\s*,(.*?)\n\}", bib, flags=re.S):
        a = re.search(r"author\s*=\s*\{(.*?)\},?\s*\n", m.group(2), flags=re.S)
        if a:
            out[m.group(1)] = [x.strip() for x in re.split(r"\s+and\s+", a.group(1))]
    return out


def braces_balanced(tex: str) -> bool:
    t = strip_comments(tex).replace(r"\\", "  ").replace(r"\{", "  ").replace(r"\}", "  ")  # line breaks, literal braces
    depth = 0
    for ch in t:
        depth += (ch == "{") - (ch == "}")
        if depth < 0:
            return False
    return depth == 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    errors, warnings = [], []
    main_tex = (PAPER / "main.tex").read_text(encoding="utf-8")
    files = {"main": main_tex}
    for name in re.findall(r"\\input\{([^}]+)\}", strip_comments(main_tex)):
        path = PAPER / (name if name.endswith(".tex") else name + ".tex")
        if not path.exists():
            errors.append(f"\\input{{{name}}}: file missing")
            continue
        files[name] = path.read_text(encoding="utf-8")
        for sub in re.findall(r"\\input\{([^}]+)\}", strip_comments(files[name])):
            sp = PAPER / (sub if sub.endswith(".tex") else sub + ".tex")
            if sp.exists():
                files[sub] = sp.read_text(encoding="utf-8")
            else:
                errors.append(f"\\input{{{sub}}} (in {name}): file missing")
    all_tex = "\n".join(strip_comments(t) for t in files.values())

    for name, tex in files.items():
        if not braces_balanced(tex):
            errors.append(f"{name}: unbalanced braces")
        for env in set(re.findall(r"\\begin\{([^}]+)\}", strip_comments(tex))):
            b = len(re.findall(r"\\begin\{" + re.escape(env) + r"\}", strip_comments(tex)))
            e = len(re.findall(r"\\end\{" + re.escape(env) + r"\}", strip_comments(tex)))
            if b != e:
                errors.append(f"{name}: \\begin{{{env}}} x{b} but \\end{{{env}}} x{e}")

    bib = (PAPER / "references.bib").read_text(encoding="utf-8")
    entries = bib_entries(bib)
    cited = []
    for group in re.findall(r"\\cite\{([^}]+)\}", all_tex):
        cited += [k.strip() for k in group.split(",")]
    for k in sorted(set(cited) - set(entries)):
        errors.append(f"\\cite{{{k}}}: not in references.bib")
    unused = sorted(set(entries) - set(cited))
    for key, names in bib_authors(bib).items():  # MIPRO: all names unless six or more ("others" = et al.)
        if names[-1] != "others" and len(names) >= 6:
            warnings.append(f"{key}: {len(names)} authors listed in full (allowed; 'and others' would save space)")

    labels = set(re.findall(r"\\label\{([^}]+)\}", all_tex))
    for r in sorted(set(re.findall(r"\\ref\{([^}]+)\}", all_tex)) - labels):
        errors.append(f"\\ref{{{r}}}: no matching \\label")

    abstract = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", strip_comments(main_tex), flags=re.S)
    if abstract:
        body = re.sub(r"\\todo\{[^{}]*\}", "", abstract.group(1))
        n = words(body)
        if n > ABSTRACT_MAX:
            errors.append(f"abstract: {n} words (MIPRO limit {ABSTRACT_MAX})")
        if re.search(r"\\cite|\$|\\footnote|[\\^_&#]", re.sub(r"\\todo\{[^{}]*\}", "", body)):
            errors.append("abstract: citation, math, footnote or special character (not allowed by the template)")
        abstract_words = n
    else:
        errors.append("no abstract")
        abstract_words = 0
    title = re.search(r"\\title\{(.*?)\}\n", main_tex)
    if title and re.search(r"[$\\^_&#]", title.group(1)):
        errors.append("title: math or special characters (not allowed by the template)")

    todos = []
    for name, tex in files.items():
        for i, line in enumerate(strip_comments(tex).splitlines(), 1):
            for m in re.finditer(r"\\todo\{", line):
                todos.append(f"{name}:{i}: {line[m.end():m.end() + 90].strip()}")
    placeholders = []
    for name, tex in files.items():
        for m in re.finditer(r"\\figureorplaceholder(?:\[[^\]]*\])?\{([^}]+)\}", strip_comments(tex)):
            if not (PAPER / "figures" / m.group(1)).exists():
                placeholders.append(f"{name}: figures/{m.group(1)} (placeholder shown)")

    print("Section words (running text, floats excluded) vs budget:")
    total = 0
    for name, budget in BUDGET.items():
        key = f"sections/{name}"
        n = words(files.get(key, ""))
        total += n
        flag = "  over" if n > budget * 1.1 else ""
        print(f"  {name:18s} {n:5d} / {budget:4d}{flag}")
    print(f"  {'total':18s} {total:5d} / {sum(BUDGET.values()):4d}   abstract: {abstract_words} / {ABSTRACT_MAX}")
    print(f"\nBibliography: {len(entries)} entries, {len(set(cited))} cited, {len(unused)} unused "
          f"(not printed): {', '.join(unused) if unused else '-'}")
    for title_, items in (("Errors", errors), ("Warnings", warnings), ("Missing figures", placeholders),
                          ("TODOs left", todos)):
        print(f"\n{title_}: {len(items)}")
        for x in items:
            print(f"  - {x}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
