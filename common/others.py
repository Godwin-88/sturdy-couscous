"""The day someone other than the owner uses the platform (plan NR8, NR9). What the law asks is for a lawyer in each country to
say; here it is only made sure that the question was answered, in writing, before anyone else is let in.

  consent(person, purpose)   True only while the last word of this person on this purpose is yes. No record is a no.
  missing(country, service)  what stands between us and this service: no signed clearance in force, or a duty not done or overdue."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

PURPOSES = {"marketing": "Messages about products", "profile": "Keeping data on how this person uses the platform", "share": "Passing data to another company"}
SERVICES = {"accounts": "Accounts for other people", "signals": "Forecasts and signals for other people", "performance": "Showing our results to other people"}


def consent(conn, person: str, purpose: str) -> bool:
    """Asked immediately before each use, never remembered: taking it back works at once."""
    with conn.cursor() as cur:
        cur.execute("SELECT given FROM consents WHERE person = %s AND purpose = %s ORDER BY id DESC LIMIT 1", (person, purpose))
        row = cur.fetchone()
    return bool(row and row[0])


def say(conn, person: str, purpose: str, given: bool, wording: str, by: str) -> None:
    """Write down a yes or a no, with the words the person was shown."""
    if purpose not in PURPOSES:
        raise ValueError(f"the purpose is one of: {', '.join(PURPOSES)}")
    if not person.strip() or not wording.strip():
        raise ValueError("who it is and the words they were shown are both needed")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO consents (person, purpose, given, wording, recorded_by) VALUES (%s, %s, %s, %s, %s)", (person.strip(), purpose, given, wording.strip(), by))


def _rows(conn, sql: str) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def duties(conn) -> List[Dict[str, Any]]:
    return _rows(conn, "SELECT DISTINCT ON (country, service, duty) id, country, service, duty, owner, review_on, done, note, recorded_at FROM obligations ORDER BY country, service, duty, id DESC")


def clearances(conn) -> List[Dict[str, Any]]:
    return _rows(conn, "SELECT DISTINCT ON (country, service) id, country, service, granted, signed_by, signed_on, valid_until, document, recorded_at FROM clearances ORDER BY country, service, id DESC")


def missing(conn, country: str, service: str, day: date) -> List[str]:
    got = next((c for c in clearances(conn) if (c["country"], c["service"]) == (country, service)), None)
    out = []
    if not got or not got["granted"]:
        out.append("no signed clearance is on record")
    elif not got["signed_on"] <= day <= got["valid_until"]:
        out.append(f"the clearance runs from {got['signed_on']} to {got['valid_until']}")
    for d in duties(conn):
        if (d["country"], d["service"]) == (country, service):
            if not d["done"]:
                out.append(f"not done: {d['duty']} ({d['owner']})")
            elif d["review_on"] < day:
                out.append(f"to be looked at again since {d['review_on']}: {d['duty']} ({d['owner']})")
    return out


def _service(country: str, service: str) -> str:
    country = country.strip().upper()
    if len(country) != 2 or not country.isascii() or not country.isalpha():
        raise ValueError("a country is two letters, such as KE or DE")
    if service not in SERVICES:
        raise ValueError(f"the service is one of: {', '.join(SERVICES)}")
    return country


def add_duty(conn, country: str, service: str, duty: str, owner: str, review_on: date, done: bool, note: str, by: str) -> None:
    country = _service(country, service)
    if not duty.strip() or not owner.strip():
        raise ValueError("a duty needs its text and the person who answers for it")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO obligations (country, service, duty, owner, review_on, done, note, recorded_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (country, service, duty.strip(), owner.strip(), review_on, done, note.strip() or None, by))


def add_clearance(conn, country: str, service: str, granted: bool, signed_by: str, signed_on: date, valid_until: date, document: str, by: str) -> None:
    country = _service(country, service)
    if not signed_by.strip() or not document.strip():
        raise ValueError("a clearance needs the name of who signed it and where the document is kept")
    if valid_until < signed_on:
        raise ValueError("it cannot end before it was signed")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO clearances (country, service, granted, signed_by, signed_on, valid_until, document, recorded_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (country, service, granted, signed_by.strip(), signed_on, valid_until, document.strip(), by))
