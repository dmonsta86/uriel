"""Bounded, read-only manuscript production and citation preflight.

Findings are mechanical review leads. They do not establish authorship, source
support, scientific validity, Gate status, or publication authority.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from .core import (
    Refusal,
    canonical_json,
    guard_path,
    is_reparse_or_link,
    load_project,
    paths_for,
    safe_relative_path,
    sha256_bytes,
    sha256_file,
    sha256_text,
)


PREFLIGHT_SCHEMA = "uriel.paper_preflight.v1"
MAX_TEXT_BYTES = 4 * 1024 * 1024
MAX_LINES = 100_000
MAX_FINDINGS = 200
MAX_EXCERPT_CHARS = 160

_PROCESS_PATTERNS = (
    (re.compile(r"cite[^\n]{0,512}|【turn\d+(?:search|view|fetch)\d+[^】]{0,512}】"), "TOOL_CITATION_RESIDUE", "A tool citation marker remains in the manuscript."),
    (re.compile(r"\bsandbox:/(?:mnt/data/)?\S+|\bfile:///mnt/data/\S+", re.I), "SANDBOX_LINK_RESIDUE", "A local sandbox link remains in the manuscript."),
    (re.compile(r"^\s*(?:#{1,3}\s*)?(?:assistant|system|developer|tool)(?:\s+to=\S+)?\s*[:：]", re.I), "CHAT_ROLE_RESIDUE", "A chat role label appears at the start of a line."),
    (re.compile(r"\b(?:as an AI language model|I (?:cannot|can't) browse the (?:internet|web))\b|:::writing\{", re.I), "ASSISTANT_META_RESIDUE", "Assistant or drafting metadata remains in the manuscript."),
)
_PLACEHOLDER_PATTERNS = (
    (re.compile(r"\b(?:TODO|TBD|FIXME)\s*[:\]\)]|\[(?:citation needed|insert [^\]\n]{1,70})\]|<insert [^>\n]{1,70}>", re.I), "UNRESOLVED_PLACEHOLDER", "An explicit drafting placeholder needs review."),
    (re.compile(r"\bLorem ipsum\b", re.I), "FILLER_TEXT", "Filler text remains in the manuscript."),
    (re.compile(r"^(?:<{7}|={7}|>{7})(?:\s|$)"), "MERGE_CONFLICT_MARKER", "A merge-conflict marker remains in the manuscript."),
)
_ENCODING_DAMAGE_PATTERN = re.compile(
    r"\ufffd|Ã[©¨ª«¬­®¯°±²³´µ¶·¸¹º»¼½¾¿¡¢£¤¥¦§]|â€(?:”|“|™|˜|“|”|¦|¢|\x9d|\x9c)"
)
_STRAY_FOOTNOTE_SPACE = re.compile(r"\w[ \t]+[.,;](?:[¹²³⁴⁵⁶⁷⁸⁹⁰]+|\[\^\d+\])")
_CERTAINTY_PATTERN = re.compile(
    r"\b(?:proves? beyond (?:any |all )?doubt|definitively proves?|"
    r"unquestionably establishes?|guarantees? that|first ever to|"
    r"revolutionary breakthrough)\b",
    re.I,
)
_PANDOC_CITATION = re.compile(r"\[[ \t]{0,8}@([A-Za-z0-9:_-]{1,128})[^\]\n]{0,512}\]")
_PANDOC_KEY = re.compile(r"@([A-Za-z0-9:_-]+)")
_LATEX_CITATION = re.compile(r"\\cite[a-zA-Z*]{0,24}\s{0,8}(?:\[[^\]\n]{0,512}\]\s{0,8}){0,2}\{([^}\n]{0,512})\}")
_BIBITEM = re.compile(r"\\bibitem(?:\[[^\]\n]{0,512}\])?\s{0,8}\{([^}\n]{1,128})\}")
_BIBTEX = re.compile(r"^\s*@(?:article|book|inproceedings|misc|phdthesis|mastersthesis|techreport|unpublished)\s*\{\s*([^,\s{}]+)\s*,", re.I)
_PANDOC_DEFINITION = re.compile(r"^\s*\[@([A-Za-z0-9:_-]{1,128})\]\s*:")
_REFERENCE_HEADING = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\*\*\s*)?(?:\d+(?:\.\d+)*\.?\s+)?(?:references|bibliography|works cited)(?:\s*\*\*)?\s*$", re.I)
_ABSTRACT_HEADING = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\*\*\s*)?abstract(?:\s*\*\*)?\s*:?\s*$", re.I)
_ANY_HEADING = re.compile(r"^\s*#{1,6}\s+\S")
_KEYWORDS_LINE = re.compile(r"^\s*(?:\*\*\s*)?keywords?(?:\s*\*\*)?\s*:", re.I)
_NUMBERED_REFERENCE = re.compile(r"^\s*\[(\d{1,3})\]\s+\S")
_NUMBERED_CITATION = re.compile(r"\[[ \t]{0,8}(\d{1,3}(?:[ \t]{0,8}[-–,][ \t]{0,8}\d{1,3}){0,64})[ \t]{0,8}\]")
_OBJECT_REF = re.compile(r"\b(Fig(?:ure)?|Table)\.?[ \t]{1,16}(\d{1,3})\b", re.I)
_OBJECT_CAPTION = re.compile(r"^[ \t]*(?:\*\*[ \t]{0,4})?(Fig(?:ure)?|Table)\.?[ \t]{1,16}(\d{1,3})[ \t]{0,8}(?:[.:—–-]|\*\*[ \t]{0,8}[.:—–-])", re.I)
_UNRESOLVED_OBJECT = re.compile(r"\b(?:Fig(?:ure)?|Table)\.?[ \t]{1,16}\?{1,3}(?!\?)", re.I)
_LATEX_LABEL = re.compile(r"\\label\{([^}\n]{1,128})\}")
_LATEX_REF = re.compile(r"\\(?:eq|auto|page|c|C)?ref\{([^}\n]{0,128})\}")
_WORD_TOKEN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9][A-Za-zÀ-ÖØ-öø-ÿ0-9'’\-]*")

# Author-year reference entry: e.g., "Beattie, T., Smilenova, B., & Mazzuca, A. (2020). Title..."
_SURNAME = r"[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ'’\-]{1,40}(?:\s+[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ'’\-]{1,40})?"
_AUTHOR_YEAR_REF_ENTRY = re.compile(
    r"^\s*(?:[-*]\s+|\d+\.\s+)?"
    r"(?P<surname>[A-ZÀ-ÖØ-Þ](?:(?:de|del|della|di|du|la|le|van|von|st\.)\s+)?[A-Za-zÀ-ÖØ-öø-ÿ'’\-]{1,40})"
    r",\s+(?:[A-ZÀ-ÖØ-Þ]\.|[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+)"
    r"[^\n()]{0,360}?\(\s*(?P<year>(?:19|20)\d{2}[a-z]?|in press|n\.d\.)\s*\)"
)
# Narrative citation: "Smith (2020)", "Smith and Jones (2020)", "Beattie, Smilenova, and Mazzuca (2020)", "Smith et al. (2020)"
_NARRATIVE_CITE = re.compile(
    r"\b(?P<surname>[A-ZÀ-ÖØ-Þ](?:(?:de|del|della|di|du|la|le|van|von)\s+)?[A-Za-zÀ-ÖØ-öø-ÿ'’\-]{1,40})"
    r"(?:"
    r"\s+et\s+al\.?"
    r"|(?:\s*,\s*" + _SURNAME + r"){0,5}\s*,?\s+(?:and|&)\s+" + _SURNAME
    + r")?"
    r"\s*\(\s*(?P<years>(?:19|20)\d{2}[a-z]?(?:\s*,\s*(?:19|20)\d{2}[a-z]?)*|in press|n\.d\.)"
    r"(?:\s*,\s*pp?\.\s*\d+(?:[-–]\d+)?)?\s*\)"
)
_PAREN_BLOCK = re.compile(r"\(([^()\n]{4,320})\)")
_PAREN_SEGMENT = re.compile(
    r"^(?:(?:see(?:\s+also)?|cf\.|e\.g\.,?|i\.e\.,?|for example,?|for a review,\s*see|as cited in)\s+)?"
    r"(?P<surname>[A-ZÀ-ÖØ-Þ](?:(?:de|del|della|di|du|la|le|van|von)\s+)?[A-Za-zÀ-ÖØ-öø-ÿ'’\-]{1,40})"
    r"(?:\s+et\s+al\.?|(?:\s*,\s*" + _SURNAME + r"){0,5}\s*,?\s*(?:&|and)\s+" + _SURNAME + r")?"
    r"\s*,\s*(?P<years>(?:19|20)\d{2}[a-z]?(?:\s*,\s*(?:19|20)\d{2}[a-z]?)*|in press|n\.d\.)"
    r"(?:\s*,\s*pp?\.\s*\d+(?:[-–]\d+)?)?$"
)
_NON_AUTHOR_HEADWORDS = frozenset({
    "table", "tables", "figure", "figures", "fig", "section", "sections", "appendix", "chapter",
    "study", "studies", "experiment", "experiments", "model", "models", "equation", "eq",
    "phase", "step", "stage", "panel", "hypothesis", "claim", "supplement", "version", "act",
    "title", "rule", "article", "amendment", "january", "february", "march", "april", "may",
    "june", "july", "august", "september", "october", "november", "december",
})

# Double-blind anonymization patterns (opt-in via anonymized=True)
_ORCID_PATTERN = re.compile(r"\borcid\.org/\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b|\bORCID\s*[:#]?\s*\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b", re.I)
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,12}\b")
_CORRESPONDENCE_PATTERN = re.compile(r"\bcorrespondence\s+concerning\s+this\s+article\b|\bcorresponding\s+author\s*:", re.I)
_SELF_CITE_PATTERN = re.compile(
    r"\b(?:in\s+our\s+(?:prior|previous|earlier|recent)\s+(?:work|study|studies|paper|article|manuscript)|"
    r"we\s+previously\s+(?:reported|published|demonstrated|established)\b)",
    re.I,
)


def _normalize_surname(raw: str) -> str:
    return " ".join(raw.replace("’", "'").strip().casefold().split())


def _refusal(message: str, code: str) -> Refusal:
    return Refusal(
        message,
        code=code,
        repairs=[
            "Select one bounded, strict UTF-8 manuscript or extracted-text copy.",
            "Preserve the original and review a smaller section when the paper exceeds the limit.",
            "Fix the input format, then rerun the read-only preflight.",
        ],
    )


def _excerpt(line: str) -> str:
    clean = " ".join(line.strip().split())
    if len(clean) > MAX_EXCERPT_CHARS:
        return clean[: MAX_EXCERPT_CHARS - 1] + "…"
    return clean


def _read_manuscript(root: Path, relative_path: str) -> Tuple[Path, bytes, str]:
    safe = safe_relative_path(relative_path)
    target = guard_path(root, root / safe, must_exist=True)
    if not target.is_file() or is_reparse_or_link(target):
        raise _refusal("Paper preflight requires one regular project-local manuscript.", "PREFLIGHT_FILE_REQUIRED")
    if target.stat().st_size > MAX_TEXT_BYTES:
        raise _refusal("Paper preflight manuscript exceeds the bounded input limit.", "PREFLIGHT_TEXT_TOO_LARGE")
    with target.open("rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise _refusal("Paper preflight requires a regular manuscript file.", "PREFLIGHT_FILE_REQUIRED")
        raw = stream.read(MAX_TEXT_BYTES + 1)
    if len(raw) > MAX_TEXT_BYTES:
        raise _refusal("Paper preflight manuscript exceeds the bounded input limit.", "PREFLIGHT_TEXT_TOO_LARGE")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _refusal("Paper preflight manuscript is not strict UTF-8.", "PREFLIGHT_UTF8_REQUIRED") from exc
    return target, raw, text


def _paragraphs(lines: Sequence[str]) -> List[Tuple[int, str]]:
    paragraphs: List[Tuple[int, str]] = []
    pieces: List[str] = []
    start = 0
    fenced = False
    for number, line in enumerate(lines, start=1):
        if re.match(r"^\s*(```|~~~)", line):
            if pieces:
                paragraphs.append((start, " ".join(pieces)))
                pieces = []
            fenced = not fenced
            continue
        if fenced or not line.strip() or line.lstrip().startswith(("#", ">", "|")):
            if pieces:
                paragraphs.append((start, " ".join(pieces)))
                pieces = []
            continue
        if not pieces:
            start = number
        pieces.append(line.strip())
    if pieces:
        paragraphs.append((start, " ".join(pieces)))
    return paragraphs


def _word_counts(lines: Sequence[str]) -> Tuple[int, Optional[int], int]:
    """Return (total_prose_words, abstract_words_or_None, abstract_heading_line)."""
    total_words = 0
    abstract_words: Optional[int] = None
    in_abstract = False
    abstract_line = 0
    fenced = False

    for number, line in enumerate(lines, start=1):
        if re.match(r"^\s*(```|~~~)", line):
            fenced = not fenced
            continue
        if fenced:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if _ABSTRACT_HEADING.fullmatch(stripped):
            in_abstract = True
            abstract_line = number
            if abstract_words is None:
                abstract_words = 0
            continue
        if in_abstract and (_ANY_HEADING.match(line) or _KEYWORDS_LINE.match(line) or _REFERENCE_HEADING.fullmatch(stripped)):
            in_abstract = False

        if not stripped.startswith("#"):
            clean = re.sub(r"`[^`\n]*`|\bhttps?://\S+", " ", stripped)
            count = len(_WORD_TOKEN.findall(clean))
            total_words += count
            if in_abstract and abstract_words is not None:
                abstract_words += count

    return total_words, abstract_words, abstract_line


def _extract_author_year_citations_in_line(line: str) -> List[Tuple[str, str, str]]:
    """Extract (normalized_surname, normalized_year, raw_display) from one prose line."""
    found: List[Tuple[str, str, str]] = []
    # 1. Narrative citations: "Smith and Jones (2020)" / "Beattie, Smilenova, and Mazzuca (2020)"
    for match in _NARRATIVE_CITE.finditer(line):
        raw_surname = match.group("surname")
        norm_surname = _normalize_surname(raw_surname)
        if norm_surname in _NON_AUTHOR_HEADWORDS:
            continue
        for yr in match.group("years").split(","):
            yr_clean = yr.strip().casefold()
            if yr_clean:
                found.append((norm_surname, yr_clean, "{0} ({1})".format(raw_surname.strip(), yr.strip())))

    # 2. Parenthetical citations: "(Smith & Jones, 2020; Lee et al., 2022)"
    for block in _PAREN_BLOCK.finditer(line):
        inner = block.group(1)
        for seg in inner.split(";"):
            seg_clean = seg.strip()
            m_seg = _PAREN_SEGMENT.match(seg_clean)
            if not m_seg:
                continue
            raw_surname = m_seg.group("surname")
            norm_surname = _normalize_surname(raw_surname)
            if norm_surname in _NON_AUTHOR_HEADWORDS:
                continue
            for yr in m_seg.group("years").split(","):
                yr_clean = yr.strip().casefold()
                if yr_clean:
                    found.append((norm_surname, yr_clean, "({0}, {1})".format(raw_surname.strip(), yr.strip())))
    return found


def analyze_text(
    text: str,
    *,
    anonymized: bool = False,
    author_terms: Sequence[str] = (),
    check_author_year: Optional[bool] = None,
    max_abstract_words: Optional[int] = None,
    min_words: Optional[int] = None,
    max_words: Optional[int] = None,
) -> Dict[str, Any]:
    """Return bounded deterministic review leads for already extracted UTF-8 text.

    The function performs no file, network, subprocess, or model operation.
    Citations are checked against bibliography keys or Author-Year entries only
    when explicit local inventories are present in the supplied text; semantic
    source support is never decided.
    """
    if not isinstance(text, str):
        raise _refusal("Paper preflight requires text, not binary or a parsed object.", "PREFLIGHT_TEXT_REQUIRED")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise _refusal("Paper preflight requires valid UTF-8 text.", "PREFLIGHT_UTF8_REQUIRED") from exc
    if size > MAX_TEXT_BYTES:
        raise _refusal("Paper preflight text exceeds the bounded input limit.", "PREFLIGHT_TEXT_TOO_LARGE")
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise _refusal("Paper preflight text exceeds the bounded line limit.", "PREFLIGHT_LINE_LIMIT")

    findings: List[Dict[str, Any]] = []
    suppressed = 0
    seen: Set[Tuple[str, int]] = set()

    def add(check_id: str, severity: str, number: int, message: str, line: str) -> None:
        nonlocal suppressed
        key = (check_id, number)
        if key in seen:
            return
        seen.add(key)
        if len(findings) >= MAX_FINDINGS:
            suppressed += 1
            return
        findings.append({
            "check_id": check_id,
            "severity": severity,
            "line": number,
            "message": message,
            "excerpt": _excerpt(line),
        })

    bibliography_keys: Set[str] = set()
    numeric_entries: Set[int] = set()
    author_year_entries: Dict[Tuple[str, str], Tuple[int, str]] = {}
    bibliography_start: Optional[int] = None
    captions: Dict[str, Set[str]] = {"figure": set(), "table": set()}
    labels: Set[str] = set()

    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if bibliography_start is None and len(stripped) <= 128 and _REFERENCE_HEADING.fullmatch(stripped):
            bibliography_start = number
        for pattern in (_BIBITEM, _BIBTEX, _PANDOC_DEFINITION):
            match = pattern.search(line)
            if match:
                bibliography_keys.add(match.group(1))
        if bibliography_start is not None and number > bibliography_start:
            match = _NUMBERED_REFERENCE.match(line)
            if match:
                value = int(match.group(1))
                if value in numeric_entries:
                    add("DUPLICATE_NUMERIC_REFERENCE", "WARNING", number, "This numbered bibliography entry appears more than once.", line)
                numeric_entries.add(value)
            ay_match = _AUTHOR_YEAR_REF_ENTRY.match(line)
            if ay_match:
                ay_key = (_normalize_surname(ay_match.group("surname")), ay_match.group("year").strip().casefold())
                author_year_entries.setdefault(ay_key, (number, line))
        caption = _OBJECT_CAPTION.match(line)
        if caption:
            kind = "table" if caption.group(1).casefold() == "table" else "figure"
            if caption.group(2) in captions[kind]:
                add("DUPLICATE_OBJECT_CAPTION", "WARNING", number, "This {0} caption number appears more than once.".format(kind), line)
            captions[kind].add(caption.group(2))
        for label in _LATEX_LABEL.findall(line):
            labels.add(label)

    # Activate Author-Year concordance automatically when >=2 Author-Year bibliography entries exist
    # (and neither Pandoc keys nor numbered references dominate), or when explicitly requested.
    run_author_year = (
        bool(author_year_entries) if check_author_year is True
        else (False if check_author_year is False else (len(author_year_entries) >= 2 and not numeric_entries))
    )
    cited_author_years: Set[Tuple[str, str]] = set()
    clean_author_terms = [t.strip() for t in author_terms if isinstance(t, str) and len(t.strip()) >= 2]
    author_term_patterns = [
        (term, re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.I))
        for term in clean_author_terms
    ]

    fenced = False
    for number, line in enumerate(lines, start=1):
        if re.match(r"^\s*(```|~~~)", line):
            fenced = not fenced
        for pattern, check_id, message in _PROCESS_PATTERNS:
            if pattern.search(line):
                add(check_id, "ERROR", number, message, line)
        for pattern, check_id, message in _PLACEHOLDER_PATTERNS:
            if pattern.search(line):
                add(check_id, "WARNING", number, message, line)
        if not fenced and _ENCODING_DAMAGE_PATTERN.search(line):
            add("ENCODING_DAMAGE_RESIDUE", "WARNING", number, "Possible mojibake or replacement-character encoding damage appears on this line.", line)
        if not fenced and _STRAY_FOOTNOTE_SPACE.search(line):
            add("STRAY_SPACE_BEFORE_FOOTNOTE", "WARNING", number, "Stray whitespace appears immediately before punctuation and a footnote marker.", line)
        if _CERTAINTY_PATTERN.search(line):
            add("CERTAINTY_OR_HYPE_LEAD", "INFO", number, "Review whether this strong wording is supported and properly scoped.", line)
        if _UNRESOLVED_OBJECT.search(line):
            add("UNRESOLVED_OBJECT_REFERENCE", "WARNING", number, "A figure or table reference still has an unresolved number.", line)

        if anonymized and not fenced:
            if _ORCID_PATTERN.search(line):
                add("ANONYMIZATION_ORCID_LEAK", "ERROR", number, "An ORCID identifier appears in a double-anonymized manuscript.", line)
            if _EMAIL_PATTERN.search(line) or _CORRESPONDENCE_PATTERN.search(line):
                add("ANONYMIZATION_CONTACT_LEAK", "ERROR", number, "Author contact or correspondence metadata appears in a double-anonymized manuscript.", line)
            if _SELF_CITE_PATTERN.search(line):
                add("ANONYMIZATION_SELF_CITATION_LEAK", "WARNING", number, "First-person prior-work phrasing may disclose author identity under double-blind review.", line)
            for term, term_re in author_term_patterns:
                if term_re.search(line):
                    add("ANONYMIZATION_AUTHOR_TERM", "ERROR", number, "Declared author-identifying term '{0}' remains unredacted.".format(term), line)
                    break

        if "[@" in line and line.count("[@") > len(_PANDOC_CITATION.findall(line)) + len(_PANDOC_DEFINITION.findall(line)):
            add("MALFORMED_CITATION", "WARNING", number, "A bracketed citation appears unclosed or malformed.", line)
        if "\\cite" in line and len(re.findall(r"\\cite[a-zA-Z*]*", line)) > len(_LATEX_CITATION.findall(line)):
            add("MALFORMED_CITATION", "WARNING", number, "A LaTeX citation appears unclosed or malformed.", line)
        if any(not match.group(1).strip() for match in _LATEX_CITATION.finditer(line)):
            add("MALFORMED_CITATION", "WARNING", number, "A LaTeX citation has no key.", line)
        if bibliography_keys:
            cited: Set[str] = set()
            if not _PANDOC_DEFINITION.match(line):
                for match in _PANDOC_CITATION.finditer(line):
                    cited.update(_PANDOC_KEY.findall(match.group(0)))
            for match in _LATEX_CITATION.finditer(line):
                cited.update(part.strip() for part in match.group(1).split(",") if part.strip())
            unknown = sorted(cited - bibliography_keys)
            if unknown:
                add("UNMATCHED_BIBLIOGRAPHY_KEY", "WARNING", number, "Citation key(s) absent from explicit local bibliography: {0}.".format(", ".join(unknown[:5])), line)

        if numeric_entries and (bibliography_start is None or number < bibliography_start):
            cited_numbers: Set[int] = set()
            for match in _NUMBERED_CITATION.finditer(line):
                body = match.group(1).replace("–", "-")
                for part in body.split(","):
                    part = part.strip()
                    if "-" in part:
                        bounds = part.split("-", 1)
                        low, high = int(bounds[0]), int(bounds[1])
                        if low > high or high - low > 100:
                            add("MALFORMED_NUMERIC_CITATION", "WARNING", number, "A numeric citation range is reversed or unusually large.", line)
                        else:
                            cited_numbers.update(range(low, high + 1))
                    else:
                        cited_numbers.add(int(part))
            unknown_numbers = sorted(cited_numbers - numeric_entries)
            if unknown_numbers:
                add("UNMATCHED_NUMERIC_REFERENCE", "WARNING", number, "Citation number(s) absent from the explicit local reference list: {0}.".format(", ".join(map(str, unknown_numbers[:5]))), line)

        if run_author_year and not fenced and (bibliography_start is None or number < bibliography_start):
            ay_cites = _extract_author_year_citations_in_line(line)
            missing_displays: List[str] = []
            for surname_norm, yr_norm, disp in ay_cites:
                pair = (surname_norm, yr_norm)
                # Accept exact (surname, year) or disambiguated letter suffix (e.g. 2022a/2022b when citing 2022)
                matched_keys = [
                    k for k in author_year_entries
                    if k == pair or (len(yr_norm) == 4 and k[0] == surname_norm and k[1].startswith(yr_norm) and len(k[1]) == 5)
                ]
                if matched_keys:
                    cited_author_years.update(matched_keys)
                else:
                    if disp not in missing_displays:
                        missing_displays.append(disp)
            if missing_displays:
                add(
                    "UNMATCHED_AUTHOR_YEAR_CITATION",
                    "WARNING",
                    number,
                    "In-text Author-Year citation(s) absent from local References: {0}.".format(", ".join(missing_displays[:4])),
                    line,
                )

        if not _OBJECT_CAPTION.match(line):
            for match in _OBJECT_REF.finditer(line):
                kind = "table" if match.group(1).casefold() == "table" else "figure"
                if captions[kind] and match.group(2) not in captions[kind]:
                    add("UNMATCHED_OBJECT_REFERENCE", "WARNING", number, "This {0} number has no matching caption in the supplied text.".format(kind), line)
        for match in _LATEX_REF.finditer(line):
            key = match.group(1)
            if not key or (labels and key not in labels):
                add("UNMATCHED_LATEX_REFERENCE", "WARNING", number, "This LaTeX reference is empty or absent from the explicit local labels.", line)
        if "\\ref{" in line and len(re.findall(r"\\(?:eq|auto|page|c|C)?ref\{", line)) > len(_LATEX_REF.findall(line)):
            add("MALFORMED_LATEX_REFERENCE", "WARNING", number, "A LaTeX reference appears unclosed or malformed.", line)

    if run_author_year:
        for ay_key, (ref_line_no, ref_line_text) in sorted(author_year_entries.items(), key=lambda kv: kv[1][0]):
            if ay_key not in cited_author_years:
                add(
                    "UNCITED_BIBLIOGRAPHY_ENTRY",
                    "INFO",
                    ref_line_no,
                    "Bibliography entry ({0}, {1}) is not cited in the manuscript body.".format(ay_key[0].title(), ay_key[1]),
                    ref_line_text,
                )

    first_paragraph: Dict[str, int] = {}
    for number, paragraph in _paragraphs(lines):
        normalized = " ".join(paragraph.casefold().split())
        if len(normalized) < 100:
            continue
        first = first_paragraph.get(normalized)
        if first is None:
            first_paragraph[normalized] = number
        else:
            add("DUPLICATE_PARAGRAPH", "WARNING", number, "This paragraph repeats the text beginning on line {0}.".format(first), paragraph)

    total_words, abstract_words, abstract_line = _word_counts(lines)
    if max_abstract_words is not None and max_abstract_words > 0 and abstract_words is not None and abstract_words > max_abstract_words:
        add(
            "ABSTRACT_WORD_LIMIT_EXCEEDED",
            "WARNING",
            max(1, abstract_line),
            "Abstract contains {0} words, exceeding the declared {1}-word limit.".format(abstract_words, max_abstract_words),
            lines[max(0, abstract_line - 1)] if lines else "Abstract",
        )
    if min_words is not None and min_words > 0 and total_words < min_words:
        add(
            "MANUSCRIPT_WORD_BUDGET_MISMATCH",
            "WARNING",
            1,
            "Manuscript prose contains {0} words, below the declared {1}-word minimum.".format(total_words, min_words),
            lines[0] if lines else "",
        )
    if max_words is not None and max_words > 0 and total_words > max_words:
        add(
            "MANUSCRIPT_WORD_BUDGET_MISMATCH",
            "WARNING",
            1,
            "Manuscript prose contains {0} words, exceeding the declared {1}-word maximum.".format(total_words, max_words),
            lines[0] if lines else "",
        )

    counts = {severity: sum(row["severity"] == severity for row in findings) for severity in ("ERROR", "WARNING", "INFO")}
    return {
        "schema": PREFLIGHT_SCHEMA,
        "schema_version": 1,
        "status": "REVIEW_REQUIRED" if findings or suppressed else "NO_DETERMINISTIC_LEADS",
        "findings": findings,
        "summary": {
            "input_bytes": size,
            "line_count": len(lines),
            "word_count": total_words,
            "abstract_word_count": abstract_words,
            "displayed_finding_count": len(findings),
            "suppressed_finding_count": suppressed,
            "findings_truncated": suppressed > 0,
            "displayed_severity_counts": counts,
            "explicit_bibliography_key_count": len(bibliography_keys),
            "explicit_numeric_reference_count": len(numeric_entries),
            "explicit_author_year_reference_count": len(author_year_entries),
            "figure_caption_count": len(captions["figure"]),
            "table_caption_count": len(captions["table"]),
            "anonymized_mode": bool(anonymized),
        },
        "manual_review_required": True,
        "boundaries": {
            "advisory_only": True,
            "scientific_truth_decided": False,
            "citation_support_decided": False,
            "gate_authority": False,
            "publication_authority": False,
            "authorship_inference": "NOT_PERFORMED",
            "network_requests": 0,
            "provider_calls": 0,
            "writes": 0,
        },
    }


def preflight_paper(
    root: Union[Path, str],
    manuscript_path: str,
    *,
    anonymized: bool = False,
    author_terms: Sequence[str] = (),
    check_author_year: Optional[bool] = None,
    max_abstract_words: Optional[int] = None,
    min_words: Optional[int] = None,
    max_words: Optional[int] = None,
) -> Dict[str, Any]:
    """Inspect one confined initialized-project manuscript without writing state."""
    paths = paths_for(root)
    project = load_project(paths.root)
    manuscript, raw, text = _read_manuscript(paths.root, manuscript_path)
    result = analyze_text(
        text,
        anonymized=anonymized,
        author_terms=author_terms,
        check_author_year=check_author_year,
        max_abstract_words=max_abstract_words,
        min_words=min_words,
        max_words=max_words,
    )
    result["project_id"] = project["project_id"]
    result["project_sha256"] = sha256_file(paths.project)
    result["manuscript"] = {
        "path": manuscript.relative_to(paths.root).as_posix(),
        "sha256": sha256_bytes(raw),
        "size_bytes": len(raw),
    }
    result["report_sha256"] = sha256_text(canonical_json(result))
    return result


__all__ = ["PREFLIGHT_SCHEMA", "analyze_text", "preflight_paper"]
