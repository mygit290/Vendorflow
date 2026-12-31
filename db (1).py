"""Saves cases and their history. Uses Supabase if its secrets are set, otherwise SQLite."""
import json
import sqlite3
from datetime import datetime, timezone

import streamlit as st

SQLITE_FILE = "vendorflow_v2.db"
JSON_COLUMNS = ("form", "docs", "results", "resolutions", "versions")


@st.cache_resource
def _supabase():
    try:
        url, key = st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"]
    except (KeyError, FileNotFoundError):
        return None
    from supabase import create_client
    return create_client(url, key)


def is_permanent():
    return _supabase() is not None


def _sqlite():
    con = sqlite3.connect(SQLITE_FILE)
    con.row_factory = sqlite3.Row
    con.execute("""create table if not exists cases (id integer primary key, created_at, submitted_by,
        legal_name, pan, gstin, account_number, status, reason, form, docs, results,
        resolutions, versions)""")
    con.execute("""create table if not exists events (id integer primary key, case_id, at, actor,
        action, detail)""")
    return con


def _insert(table, row):
    client = _supabase()
    if client:
        return client.table(table).insert(row).execute().data[0]["id"]
    con = _sqlite()
    with con:
        marks = ", ".join("?" for _ in row)
        new_id = con.execute(f"insert into {table} ({', '.join(row)}) values ({marks})",
                             list(row.values())).lastrowid
    con.close()
    return new_id


def _select(table, column=None, value=None):
    client = _supabase()
    if client:
        query = client.table(table).select("*")
        if column:
            query = query.eq(column, value)
        return query.order("id").execute().data
    con = _sqlite()
    where = f" where {column} = ?" if column else ""
    rows = con.execute(f"select * from {table}{where} order by id", [value] if column else [])
    found = [dict(r) for r in rows]
    con.close()
    return found


def _update(case_id, row):
    client = _supabase()
    if client:
        client.table("cases").update(row).eq("id", case_id).execute()
        return
    con = _sqlite()
    with con:
        con.execute(f"update cases set {', '.join(c + ' = ?' for c in row)} where id = ?",
                    [*row.values(), case_id])
    con.close()


def _load(row):
    return {**row, **{c: json.loads(row[c]) for c in JSON_COLUMNS}}


def add_event(case_id, actor, action, detail):
    _insert("events", {"case_id": case_id, "at": datetime.now(timezone.utc).isoformat(),
                       "actor": actor, "action": action, "detail": detail})


def _row(form, docs, results, status, reason, resolutions, versions):
    return {"legal_name": form["legal_name"], "pan": form["pan"], "gstin": form["gstin"],
            "account_number": form["account_number"], "status": status, "reason": reason,
            "form": json.dumps(form), "docs": json.dumps(docs), "results": json.dumps(results),
            "resolutions": json.dumps(resolutions), "versions": json.dumps(versions)}


def _version(number, by, form, docs, results, status, reason):
    return {"version": number, "at": datetime.now(timezone.utc).isoformat(), "by": by, "form": form,
            "docs": docs, "results": results, "status": status, "reason": reason}


def create_case(by, form, docs, results, status, reason):
    versions = [_version(1, by, form, docs, results, status, reason)]
    case_id = _insert("cases", {"created_at": versions[0]["at"], "submitted_by": by,
                                **_row(form, docs, results, status, reason, {}, versions)})
    add_event(case_id, by, "Submitted version 1", f"{status}. {reason}")
    return case_id


def add_version(case, by, form, docs, results, status, reason):
    """Save a resubmission. Earlier versions stay; earlier resolutions no longer apply."""
    number = len(case["versions"]) + 1
    versions = case["versions"] + [_version(number, by, form, docs, results, status, reason)]
    _update(case["id"], _row(form, docs, results, status, reason, {}, versions))
    add_event(case["id"], by, f"Submitted version {number}", f"{status}. {reason}")


def set_decision(case_id, status, reason, results, resolutions):
    _update(case_id, {"status": status, "reason": reason, "results": json.dumps(results),
                      "resolutions": json.dumps(resolutions)})


def list_cases():
    return [_load(r) for r in _select("cases")]


def get_case(case_id):
    return _load(_select("cases", "id", case_id)[0])


def list_events(case_id):
    return _select("events", "case_id", case_id)


def reset():
    """Delete every case. For demos only."""
    client = _supabase()
    if client:
        client.table("events").delete().gt("id", 0).execute()
        client.table("cases").delete().gt("id", 0).execute()
        return
    con = _sqlite()
    with con:
        con.execute("delete from events")
        con.execute("delete from cases")
    con.close()
