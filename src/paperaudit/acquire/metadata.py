"""Bibliographic metadata from Crossref and OpenAlex (task ACQ-01).

Field names follow the public API documentation (Crossref REST ``/works/{doi}``; OpenAlex Work
and Authorship objects). Parsing is defensive: any field may be missing.

* Crossref needs no key; a ``mailto`` puts requests in the polite pool.
* OpenAlex requires a (free) API key, read from ``OPENALEX_API_KEY``. Without it the OpenAlex
  step raises :class:`MissingCredential`, which callers record as ``not_run`` — never as "no data".
"""

from __future__ import annotations

import os
import re
import urllib.parse
from typing import Any

from pydantic import BaseModel, Field

from .http import HttpClient, public_url

CROSSREF = "https://api.crossref.org/works/"
OPENALEX = "https://api.openalex.org/works/"

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_ORCID_RE = re.compile(r"(\d{4}-\d{4}-\d{4}-\d{3}[\dX])")


class MissingCredential(RuntimeError):
    pass


def normalize_doi(value: str) -> str:
    """Lower-case bare DOI. Accepts ``doi:``, ``https://doi.org/``, ``http://dx.doi.org/`` forms."""
    s = value.strip()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.IGNORECASE)
    s = urllib.parse.unquote(s).strip().lower()
    if not _DOI_RE.match(s):
        raise ValueError(f"not a DOI: {value!r}")
    return s


def normalize_orcid(value: str | None) -> str | None:
    """Bare ORCID iD from any URI form (Crossref uses http://orcid.org/…, OpenAlex https://)."""
    if not value:
        return None
    m = _ORCID_RE.search(value)
    return m.group(1) if m else None


class Author(BaseModel):
    given: str | None = None
    family: str | None = None
    display_name: str | None = None
    orcid: str | None = None
    openalex_id: str | None = None
    position: str | None = None            # first | middle | last (OpenAlex)
    affiliations: list[str] = Field(default_factory=list)
    institutions: list[str] = Field(default_factory=list)   # resolved names (OpenAlex)

    @property
    def name(self) -> str:
        if self.display_name:
            return self.display_name
        return " ".join(x for x in (self.given, self.family) if x)


class Reference(BaseModel):
    key: str | None = None
    doi: str | None = None
    unstructured: str | None = None
    openalex_id: str | None = None


class Update(BaseModel):
    """A notice attached to a work: retraction, correction, expression of concern, …"""
    type: str
    doi: str | None = None
    label: str | None = None
    date: str | None = None
    source: str | None = None


class Work(BaseModel):
    doi: str
    title: str | None = None
    year: int | None = None
    container: str | None = None
    authors: list[Author] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    cited_by_count: int | None = None
    is_retracted: bool | None = None
    updates: list[Update] = Field(default_factory=list)
    relations: list[dict[str, str]] = Field(default_factory=list)
    openalex_id: str | None = None
    sources: list[str] = Field(default_factory=list)       # "crossref", "openalex"
    source_urls: list[str] = Field(default_factory=list)   # cache keys, without secrets


def _first(x: Any) -> Any:
    if isinstance(x, list):
        return x[0] if x else None
    return x


def parse_crossref(message: dict[str, Any]) -> Work:
    issued = (message.get("issued") or {}).get("date-parts") or [[None]]
    year = issued[0][0] if issued and issued[0] else None
    authors = [
        Author(given=a.get("given"), family=a.get("family"), display_name=a.get("name"),
               orcid=normalize_orcid(a.get("ORCID")),
               affiliations=[af["name"] for af in a.get("affiliation", []) if af.get("name")])
        for a in message.get("author", []) or []
    ]
    refs = []
    for r in message.get("reference", []) or []:
        doi = r.get("DOI")
        try:
            doi = normalize_doi(doi) if doi else None
        except ValueError:
            doi = None
        refs.append(Reference(key=r.get("key"), doi=doi, unstructured=r.get("unstructured")))
    updates = []
    for u in message.get("updated-by", []) or []:
        parts = ((u.get("updated") or {}).get("date-parts") or [[None]])[0]
        updates.append(Update(type=str(u.get("type", "unknown")).lower(), doi=u.get("DOI"),
                              label=u.get("label"), source=u.get("source"),
                              date="-".join(str(x) for x in parts if x) or None))
    return Work(doi=normalize_doi(message["DOI"]), title=_first(message.get("title")),
                updates=updates,
                relations=[{"type": k, "doi": normalize_doi(i["id"])}
                           for k, v in (message.get("relation") or {}).items()
                           for i in v or [] if i.get("id-type") == "doi"],
                is_retracted=any("retract" in x.type for x in updates) or None,
                year=year if isinstance(year, int) else None,
                container=_first(message.get("container-title")),
                authors=authors, references=refs,
                cited_by_count=message.get("is-referenced-by-count"),
                sources=["crossref"])


def parse_openalex(work: dict[str, Any]) -> Work:
    authors = []
    for au in work.get("authorships", []) or []:
        a = au.get("author") or {}
        authors.append(Author(
            display_name=a.get("display_name"), orcid=normalize_orcid(a.get("orcid")),
            openalex_id=a.get("id"), position=au.get("author_position"),
            affiliations=list(au.get("raw_affiliation_strings") or []),
            institutions=[i["display_name"] for i in au.get("institutions", []) or []
                          if i.get("display_name")]))
    source = ((work.get("primary_location") or {}).get("source") or {})
    return Work(doi=normalize_doi(work["doi"]), title=work.get("title") or work.get("display_name"),
                year=work.get("publication_year"), container=source.get("display_name"),
                authors=authors,
                references=[Reference(openalex_id=w) for w in work.get("referenced_works", []) or []],
                cited_by_count=work.get("cited_by_count"), is_retracted=work.get("is_retracted"),
                openalex_id=work.get("id"), sources=["openalex"])


class CrossrefClient:
    def __init__(self, http: HttpClient):
        self.http = http

    def params(self) -> dict[str, str]:
        return {"mailto": self.http.mailto} if self.http.mailto else {}

    def work(self, doi: str) -> Work | None:
        doi = normalize_doi(doi)
        url = CROSSREF + urllib.parse.quote(doi, safe="")
        data = self.http.get_json(url, self.params())
        if data is None:
            return None
        w = parse_crossref(data["message"])
        w.source_urls.append(public_url(url, self.params()))
        return w


class OpenAlexClient:
    def __init__(self, http: HttpClient, api_key: str | None = None):
        self.http = http
        self.api_key = api_key or os.environ.get("OPENALEX_API_KEY")

    def params(self) -> dict[str, str]:
        if not self.api_key:
            raise MissingCredential("OpenAlex needs an API key: set OPENALEX_API_KEY")
        p = {"api_key": self.api_key}
        if self.http.mailto:
            p["mailto"] = self.http.mailto
        return p

    def work(self, doi: str) -> Work | None:
        doi = normalize_doi(doi)
        url = OPENALEX + "doi:" + urllib.parse.quote(doi, safe="/")
        data = self.http.get_json(url, self.params())
        if data is None:
            return None
        w = parse_openalex(data)
        w.source_urls.append(public_url(url, self.params()))
        return w


def merge(crossref: Work | None, openalex: Work | None) -> Work | None:
    """Crossref is the record of what the publisher deposited; OpenAlex adds identifiers.

    OpenAlex identifiers are attached to a Crossref author only when both lists have the same
    length *and* the pair at that position agrees on the family name. Otherwise nothing is
    attached: a wrong identity is worse than a missing one (author disambiguation is confirmed by
    a human later, task INV-02).
    """
    if crossref is None or openalex is None:
        return crossref or openalex
    if crossref.doi != openalex.doi:
        raise ValueError(f"DOI mismatch: {crossref.doi} vs {openalex.doi}")
    merged = crossref.model_copy(deep=True)
    merged.sources = ["crossref", "openalex"]
    merged.source_urls = crossref.source_urls + openalex.source_urls
    merged.openalex_id = openalex.openalex_id
    merged.is_retracted = openalex.is_retracted
    if merged.cited_by_count is None:
        merged.cited_by_count = openalex.cited_by_count
    if len(crossref.authors) == len(openalex.authors):
        for a, b in zip(merged.authors, openalex.authors, strict=True):
            if not _same_person(a, b):
                continue
            a.openalex_id, a.position = b.openalex_id, b.position
            a.institutions = b.institutions
            a.orcid = a.orcid or b.orcid
    if not merged.references and openalex.references:
        merged.references = openalex.references
    return merged


def _same_person(a: Author, b: Author) -> bool:
    """Weak consistency check between a Crossref and an OpenAlex authorship at the same position."""
    if a.orcid and b.orcid:
        return a.orcid == b.orcid
    family = (a.family or "").strip().lower()
    return bool(family) and family in (b.display_name or "").lower()
