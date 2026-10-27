"""Turn mapped rows into normalised transactions and a validation report.

Severity model
  blocking  — the import cannot be committed until the mapping/options change
              (e.g. no date column, conflicting mappings, mixed currencies).
  error     — a row cannot be read; it is rejected (listed with its source row).
              Committing with rejected rows requires explicit acknowledgement.
  warning   — the row is imported, but something deserves attention
              (possible duplicate, missing description, ambiguous sign …).

Duplicate strategy (documented, never silent)
  fingerprint = date | amount in paise | normalised description | normalised reference
  * Repeats inside the file are KEPT and reported; the audit's duplicate rules
    decide whether they are a problem. Legitimate repeated payments exist.
  * Rows whose fingerprint already exists in an earlier committed import of the
    same organisation ("overlap") are kept by default and reported. With the
    option overlap="skip" they are stored as skipped (with a pointer to the
    earlier row) and excluded from the audit — never deleted.
"""
from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.imports import fields as F
from app.imports.parsing import norm_text

MAX_LISTED_ISSUES = 200
DEFAULT_OPTIONS: Dict[str, Any] = {
    "date_format": "auto",
    "amount_sign": "positive_inflow",   # single amount column: positive means money in
    "decimal_mark": ".",
    "default_currency": "INR",
    "currency_filter": None,            # when a file mixes currencies, import only this one
    "overlap": "keep",                  # keep | skip
    "header_row": None,
}


def normalise_options(options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = dict(DEFAULT_OPTIONS)
    for key, value in (options or {}).items():
        if key in out:
            out[key] = value
    if out["amount_sign"] not in ("positive_inflow", "positive_outflow"):
        out["amount_sign"] = "positive_inflow"
    if out["decimal_mark"] not in (".", ","):
        out["decimal_mark"] = "."
    if out["overlap"] not in ("keep", "skip"):
        out["overlap"] = "keep"
    out["default_currency"] = (F.parse_currency(str(out["default_currency"] or "INR")) or "INR")
    if out["date_format"] != "auto" and out["date_format"] not in F.DATE_FORMAT_LABELS:
        out["date_format"] = "auto"
    return out


def fingerprint(txn_date: Optional[str], amount_minor: Optional[int], description: str, reference: str) -> str:
    raw = f"{txn_date}|{amount_minor}|{norm_text(description)}|{norm_text(reference)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _issue(code: str, severity: str, message: str, rows: Optional[List[int]] = None, field: Optional[str] = None) -> Dict[str, Any]:
    rows = rows or []
    return {"code": code, "severity": severity, "message": message, "count": len(rows) if rows else None,
            "rows": rows[:MAX_LISTED_ISSUES], "field": field}


def check_mapping(mapping: Dict[str, Optional[str]], headers: List[str]) -> List[Dict[str, Any]]:
    """Blocking problems with the mapping itself."""
    problems: List[Dict[str, Any]] = []
    mapping = {k: v for k, v in mapping.items() if v}
    unknown_fields = [k for k in mapping if k not in F.FIELD_KEYS]
    if unknown_fields:
        problems.append(_issue("unknown_field", "blocking", f"Unknown field(s): {', '.join(unknown_fields)}."))
    missing_columns = [v for v in mapping.values() if v not in headers]
    if missing_columns:
        problems.append(_issue("unknown_column", "blocking", f"Column(s) not in this file: {', '.join(missing_columns)}."))
    by_column: Dict[str, List[str]] = defaultdict(list)
    for key, column in mapping.items():
        by_column[column].append(key)
    for column, keys in by_column.items():
        if len(keys) > 1:
            labels = ", ".join(next(f["label"] for f in F.FIELDS if f["key"] == k) for k in keys if k in F.FIELD_KEYS)
            problems.append(_issue("duplicate_mapping", "blocking", f"Column “{column}” is mapped to more than one field ({labels}). Map each column once."))
    if "date" not in mapping:
        problems.append(_issue("missing_date", "blocking", "Map the transaction date column. Every transaction needs a date.", field="date"))
    has_amount = "amount" in mapping
    has_pair = "debit" in mapping or "credit" in mapping
    if not has_amount and not has_pair:
        problems.append(_issue("missing_amount", "blocking", "Map either one Amount column, or Debit and Credit columns.", field="amount"))
    if has_amount and has_pair:
        problems.append(_issue("conflicting_amount", "blocking", "Amount and Debit/Credit are both mapped. Use one approach: a single Amount column, or Debit and Credit columns.", field="amount"))
    if has_pair and ("debit" in mapping) != ("credit" in mapping):
        only = "Debit" if "debit" in mapping else "Credit"
        problems.append(_issue("half_pair", "warning", f"Only the {only} column is mapped, so every amount will be treated as {'money out' if only == 'Debit' else 'money in'}.", field=only.lower()))
    if "direction" in mapping and has_pair:
        problems.append(_issue("direction_unused", "warning", "The Dr/Cr indicator is ignored when Debit and Credit columns are mapped.", field="direction"))
    return problems


def validate_rows(headers: List[str], rows: List[List[str]], source_rows: List[int], mapping: Dict[str, Optional[str]],
                  options: Dict[str, Any], existing_fingerprints: Optional[Dict[str, List[str]]] = None,
                  audit_period: Tuple[Optional[str], Optional[str]] = (None, None)) -> Dict[str, Any]:
    """Return {'summary', 'issues', 'records', 'blocking', 'date_format', ...}."""
    options = normalise_options(options)
    mapping = {k: v for k, v in (mapping or {}).items() if v}
    issues = check_mapping(mapping, headers)
    blocking = [i for i in issues if i["severity"] == "blocking"]
    index = {h: i for i, h in enumerate(headers)}

    def col(row: List[str], key: str) -> str:
        return row[index[mapping[key]]] if key in mapping and mapping[key] in index else ""

    # date format
    date_format, ambiguous = options["date_format"], False
    if "date" in mapping and mapping["date"] in index:
        if date_format == "auto":
            date_format, ambiguous = F.detect_date_format([col(r, "date") for r in rows])
            if date_format is None:
                blocking.append(_issue("date_unreadable", "blocking", f"Values in “{mapping['date']}” could not be read as dates in any supported format. Choose the date format manually.", field="date"))
                issues.append(blocking[-1])
            elif ambiguous:
                issues.append(_issue("date_ambiguous", "warning",
                                     f"Dates could be day-first or month-first (e.g. 03/04 = 3 April or 4 March). Read as {F.DATE_FORMAT_LABELS[date_format]}; change the date format if that is wrong.", field="date"))
    # direction column sanity
    if "direction" in mapping and "amount" in mapping:
        values = [col(r, "direction") for r in rows if col(r, "direction")]
        if values and sum(1 for v in values if F.parse_direction(v)) < 0.5 * len(values):
            blocking.append(_issue("direction_unreadable", "blocking", f"Values in “{mapping['direction']}” are not debit/credit indicators (expected Dr/Cr, Debit/Credit). Unmap that column or choose another.", field="direction"))
            issues.append(blocking[-1])
    if blocking:
        return {"blocking": True, "issues": issues, "records": [], "summary": _summary(len(rows), [], [], 0, 0), "date_format": date_format}

    records: List[Dict[str, Any]] = []
    rejected: List[Tuple[int, str]] = []
    row_warn: Dict[str, List[int]] = defaultdict(list)
    ignored_blank = 0
    currencies: Counter = Counter()
    for row, source in zip(rows, source_rows):
        raw_date, raw_desc = col(row, "date"), col(row, "description")
        try:
            if "amount" in mapping:
                amount, hint = F.parse_amount(col(row, "amount"), options["decimal_mark"])
                debit = credit = None
            else:
                debit, dhint = F.parse_amount(col(row, "debit"), options["decimal_mark"]) if "debit" in mapping else (None, None)
                credit, chint = F.parse_amount(col(row, "credit"), options["decimal_mark"]) if "credit" in mapping else (None, None)
                amount, hint = None, None
            balance = F.parse_amount(col(row, "balance"), options["decimal_mark"])[0] if "balance" in mapping else None
        except ValueError as exc:
            bad = str(exc)
            if not raw_date.strip() and not any(c.strip() for c in row if c != bad):
                ignored_blank += 1
                continue
            rejected.append((source, f"“{bad}” is not a number."))
            continue
        no_amount = (amount is None) if "amount" in mapping else (debit is None and credit is None)
        if not raw_date.strip() and no_amount:
            ignored_blank += 1  # footer/subtotal/empty line: nothing to import
            continue
        txn_date = F.parse_date(raw_date, date_format) if date_format else None
        if not raw_date.strip():
            rejected.append((source, "No date."))
            continue
        if txn_date is None:
            rejected.append((source, f"Date “{raw_date}” does not match {F.DATE_FORMAT_LABELS.get(date_format, date_format)}."))
            continue
        # amount and sign
        if "amount" in mapping:
            if amount is None:
                rejected.append((source, "No amount."))
                continue
            direction = F.parse_direction(col(row, "direction")) if "direction" in mapping else None
            if direction is None and hint:
                direction = "out" if hint == "dr" else "in"
            if direction:
                signed = abs(amount) if direction == "in" else -abs(amount)
            else:
                if "direction" in mapping and col(row, "direction").strip():
                    row_warn["direction_unknown"].append(source)
                signed = amount if options["amount_sign"] == "positive_inflow" else -amount
            debit_v = -signed if signed < 0 else Decimal(0)
            credit_v = signed if signed > 0 else Decimal(0)
        else:
            d = debit if debit is not None else Decimal(0)
            c = credit if credit is not None else Decimal(0)
            if d < 0 or c < 0:
                row_warn["negative_in_pair"].append(source)
                d, c = abs(d), abs(c)
            if d and c:
                rejected.append((source, f"Both debit ({d}) and credit ({c}) are filled; it is unclear which is correct."))
                continue
            signed = c - d
            debit_v, credit_v = d, c
        if signed == 0:
            row_warn["zero_amount"].append(source)
        currency = options["default_currency"]
        if "currency" in mapping:
            raw_ccy = col(row, "currency")
            parsed = F.parse_currency(raw_ccy)
            if raw_ccy.strip() and parsed is None:
                row_warn["currency_unknown"].append(source)
            currency = parsed or options["default_currency"]
        currencies[currency] += 1
        description = raw_desc.strip()
        if not description:
            row_warn["missing_description"].append(source)
        reference = col(row, "reference").strip()
        amount_minor = int((signed * 100).to_integral_value())
        records.append({
            "source_row": source,
            "txn_date": txn_date.isoformat(),
            "description": description,
            "amount": float(signed),
            "amount_minor": amount_minor,
            "debit": float(debit_v),
            "credit": float(credit_v),
            "currency": currency,
            "reference": reference or None,
            "account": col(row, "account").strip() or None,
            "counterparty": col(row, "counterparty").strip() or None,
            "category": col(row, "category").strip() or None,
            "balance": float(balance) if balance is not None else None,
            "fingerprint": fingerprint(txn_date.isoformat(), amount_minor, description, reference),
            "status": "accepted",
            "duplicate_of": None,
            "raw": dict(zip(headers, row)),
        })

    # currencies
    if len(currencies) > 1:
        chosen = options.get("currency_filter")
        if chosen and chosen in currencies:
            kept = []
            for r in records:
                if r["currency"] == chosen:
                    kept.append(r)
                else:
                    rejected.append((r["source_row"], f"Currency {r['currency']} excluded (importing {chosen} only)."))
            records = kept
            issues.append(_issue("currency_filtered", "warning", f"The file mixes {', '.join(sorted(currencies))}. Only {chosen} rows are imported; amounts are never converted."))
        else:
            breakdown = ", ".join(f"{c} ({n})" for c, n in currencies.most_common())
            issue = _issue("mixed_currency", "blocking", f"The file mixes currencies: {breakdown}. Totals would be meaningless, so choose one currency to import.")
            issue["currencies"] = [c for c, _ in currencies.most_common()]
            issues.append(issue)
            return {"blocking": True, "issues": issues, "records": [], "summary": _summary(len(rows), [], rejected, ignored_blank, 0), "date_format": date_format}

    # sign ambiguity
    if "amount" in mapping and "direction" not in mapping and records:
        positive = sum(1 for r in records if r["amount"] > 0)
        if positive == len(records) or positive == 0:
            issues.append(_issue("sign_ambiguous", "warning",
                                 "Every amount has the same sign, so payments and receipts cannot be told apart. Map a Dr/Cr indicator column, use Debit/Credit columns, or set how positive amounts should be read."))
    if "balance" in mapping and records:
        ok, alt = _balance_fit(records)
        if alt > ok and alt >= 0.8:
            issues.append(_issue("sign_reversed", "warning",
                                 "The running balance reconciles only if amounts are read with the opposite sign. Change “Positive amounts mean” or check the Debit/Credit mapping."))

    # duplicates inside the file (kept)
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        groups[r["fingerprint"]].append(r)
    dup_rows = [r["source_row"] for g in groups.values() if len(g) > 1 for r in g]
    if dup_rows:
        issues.append(_issue("possible_duplicate", "warning",
                             f"{len(dup_rows)} rows repeat another row exactly (same date, amount, description and reference). They are kept; the audit flags them for review.",
                             sorted(dup_rows)))
    # overlap with earlier imports
    overlap_rows: List[int] = []
    if existing_fingerprints:
        remaining = {fp: list(refs) for fp, refs in existing_fingerprints.items()}
        for r in records:
            refs = remaining.get(r["fingerprint"])
            if refs:
                earlier = refs.pop(0)
                overlap_rows.append(r["source_row"])
                if options["overlap"] == "skip":
                    r["status"] = "skipped_overlap"
                    r["duplicate_of"] = earlier
        if overlap_rows:
            verb = "will be skipped (stored, not audited)" if options["overlap"] == "skip" else "are kept"
            issues.append(_issue("overlap", "warning",
                                 f"{len(overlap_rows)} rows match transactions already imported in an earlier file; they {verb}. Change “Rows already imported” to choose.",
                                 overlap_rows))
    # period
    start, end = audit_period
    if start or end:
        outside = [r["source_row"] for r in records if (start and r["txn_date"] < start) or (end and r["txn_date"] > end)]
        if outside:
            issues.append(_issue("outside_period", "warning",
                                 f"{len(outside)} rows are dated outside the audit period ({start or '…'} to {end or '…'}). They are imported; the audit lists them separately.", outside))

    messages = {
        "direction_unknown": "Dr/Cr indicator not recognised; the amount's own sign was used.",
        "negative_in_pair": "Negative value in a Debit/Credit column; the absolute value was used.",
        "zero_amount": "Amount is zero.",
        "currency_unknown": "Currency not recognised; the default currency was used.",
        "missing_description": "No description.",
    }
    for code, rows_ in row_warn.items():
        issues.append(_issue(code, "warning", f"{len(rows_)} row(s): {messages[code]}", rows_))
    if rejected:
        issues.append(_issue("rejected", "error", f"{len(rejected)} row(s) cannot be read and will not be imported.", sorted(s for s, _ in rejected)))
    accepted = [r for r in records if r["status"] == "accepted"]
    summary = _summary(len(rows), records, rejected, ignored_blank, len(dup_rows))
    summary.update({
        "skipped_overlap": sum(1 for r in records if r["status"] == "skipped_overlap"),
        "overlap_rows": len(overlap_rows),
        "warnings": sum(1 for i in issues if i["severity"] == "warning"),
        "inflow": round(sum(r["amount"] for r in accepted if r["amount"] > 0), 2),
        "outflow": round(sum(-r["amount"] for r in accepted if r["amount"] < 0), 2),
        "currency": next(iter(currencies), options["default_currency"]) if len(currencies) <= 1 else options.get("currency_filter"),
        "date_from": min((r["txn_date"] for r in accepted), default=None),
        "date_to": max((r["txn_date"] for r in accepted), default=None),
    })
    summary["net"] = round(summary["inflow"] - summary["outflow"], 2)
    if not accepted:
        issues.append(_issue("no_rows", "blocking", "No rows can be imported with this mapping."))
    return {
        "blocking": any(i["severity"] == "blocking" for i in issues),
        "issues": issues,
        "records": records,
        "rejected": [{"row": s, "reason": r} for s, r in rejected[:MAX_LISTED_ISSUES]],
        "summary": summary,
        "date_format": date_format,
    }


def _summary(total: int, records: List[Dict[str, Any]], rejected: List[Any], ignored: int, dups: int) -> Dict[str, Any]:
    return {"total_rows": total, "accepted_rows": sum(1 for r in records if r.get("status") == "accepted"),
            "rejected_rows": len(rejected), "ignored_rows": ignored, "possible_duplicate_rows": dups}


def _fit(seq: List[Dict[str, Any]], sign: int) -> Tuple[int, int]:
    ok = n = 0
    prev = None
    for r in seq:
        if r.get("balance") is None or r.get("amount") is None:
            prev = None
            continue
        if prev is not None:
            n += 1
            if abs(prev + sign * r["amount"] - r["balance"]) <= 0.5:
                ok += 1
        prev = r["balance"]
    return ok, n


def balance_order(records: List[Dict[str, Any]]) -> Tuple[str, float, float]:
    """Which file order the running balance follows ('ascending' oldest-first or 'descending'),
    the share of rows that reconcile with amounts as read, and with the sign flipped."""
    best = ("ascending", 0.0, 0.0)
    for order, seq in (("ascending", records), ("descending", list(reversed(records)))):
        ok, n = _fit(seq, 1)
        alt, _ = _fit(seq, -1)
        if n and (ok / n > best[1] or (ok / n == best[1] and alt / n > best[2])):
            best = (order, ok / n, alt / n)
    return best


def _balance_fit(records: List[Dict[str, Any]]) -> Tuple[float, float]:
    _, ok, alt = balance_order(records)
    return ok, alt


def preview_records(records: Iterable[Dict[str, Any]], limit: int = 15) -> List[Dict[str, Any]]:
    out = []
    for r in list(records)[:limit]:
        out.append({k: r[k] for k in ("source_row", "txn_date", "description", "amount", "currency", "reference", "counterparty", "balance", "status")})
    return out
