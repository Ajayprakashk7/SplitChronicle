"""SplitChronicle: local, historical train/holdout membership checks."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import csv
from datetime import datetime, timezone
import hashlib
import hmac
import io
from itertools import islice
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

__version__ = "1.0.0"
MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 200_000
MAX_HISTORY = 1_000_000
MAX_VERSIONS = 10_000
MAX_SAMPLES = 20
SCHEMA = """
CREATE TABLE config (singleton INTEGER PRIMARY KEY CHECK(singleton=1), policy TEXT NOT NULL, keycheck TEXT NOT NULL);
CREATE TABLE versions (revision TEXT PRIMARY KEY, at TEXT NOT NULL, train INTEGER NOT NULL, validation INTEGER NOT NULL, test INTEGER NOT NULL, added INTEGER NOT NULL, removed INTEGER NOT NULL);
CREATE TABLE entities (id TEXT PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('exposed','test')), grp TEXT NOT NULL, frozen TEXT NOT NULL);
CREATE TABLE groups_seen (grp TEXT PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('exposed','test')));
CREATE TABLE current_test (id TEXT PRIMARY KEY);
PRAGMA user_version=1;
"""

class Invalid(Exception):
    """An invalid input or unverified ledger; public messages omit data."""

def emit(value):
    print(json.dumps(value, ensure_ascii=True, sort_keys=True))

def fingerprint(key, domain, value):
    """Domain-separated, keyed fingerprint of exact Unicode strings."""
    payload = json.dumps([domain, value], ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()

def require_regular(path):
    if not stat.S_ISREG(Path(path).stat().st_mode):
        raise Invalid("expected a regular file")

def read_bounded(path, limit, *, private=False):
    # Nonblocking open avoids hanging if an explicit path resolves to a FIFO
    # after the initial regular-file check. Re-check the opened descriptor.
    require_regular(path)
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise Invalid("expected a regular file")
        if private and os.name != "nt" and before.st_mode & 0o077:
            raise Invalid("key file mode permits group or other access; use chmod 600")
        data = stream.read(limit+1)
        after = os.fstat(stream.fileno())
        if (before.st_size,before.st_mtime_ns,before.st_ctime_ns) != (after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            raise Invalid("input changed during read; retry with a stable snapshot")
    if len(data) > limit:
        raise Invalid("input exceeds size limit")
    return data

def load_key(path):
    key = read_bounded(path, 32, private=True)
    if len(key) != 32:
        raise Invalid("key file must contain exactly 32 random bytes")
    return key

def new_private_file(path):
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

def keygen(path):
    with os.fdopen(new_private_file(path), "wb") as stream:
        stream.write(os.urandom(32))
    return {"status": "key_created"}

def policy_of(args):
    policy = {"id": args.id_column, "split": args.split_column,
              "group": args.group_column, "freeze": args.freeze_column or []}
    return validate_policy(policy)

def validate_policy(p):
    if not isinstance(p, dict) or set(p) != {"id","split","group","freeze"}:
        raise Invalid("invalid ledger policy")
    if not isinstance(p["freeze"], list) or len(p["freeze"]) > 32:
        raise Invalid("invalid freeze columns")
    columns = [p["id"],p["split"],*p["freeze"]]
    if p["group"] is not None:
        columns.append(p["group"])
    if any(not isinstance(c,str) or not c.strip() or c != c.strip() or len(c)>128 for c in columns):
        raise Invalid("invalid column names")
    if len(columns) != len(set(columns)):
        raise Invalid("policy column names must be distinct")
    return p

def db_connect(path, mode):
    require_regular(path)
    db = sqlite3.connect(Path(path).resolve().as_uri()+"?mode="+mode, uri=True, timeout=10, isolation_level=None)
    db.execute("PRAGMA trusted_schema=OFF")
    return db

def init(args):
    key = load_key(args.key)
    policy = policy_of(args)
    os.close(new_private_file(args.ledger))
    with closing(db_connect(args.ledger,"rw")) as db:
        db.executescript("BEGIN IMMEDIATE;"+SCHEMA)
        db.execute("INSERT INTO config VALUES (1,?,?)",(json.dumps(policy,sort_keys=True),fingerprint(key,"keycheck","v1")))
        db.commit()
    return {"status":"initialized","group_check":policy["group"] is not None,
            "frozen_columns":len(policy["freeze"])}

def load_policy(db,key):
    if db.execute("PRAGMA user_version").fetchone() != (1,):
        raise Invalid("unsupported ledger schema")
    row=db.execute("SELECT policy,keycheck FROM config WHERE singleton=1").fetchone()
    if row is None or not isinstance(row[1],str) or not hmac.compare_digest(row[1],fingerprint(key,"keycheck","v1")):
        raise Invalid("wrong key or invalid ledger configuration")
    return validate_policy(json.loads(row[0]))

def identity(value, number):
    if not value or value != value.strip() or len(value)>4096 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise Invalid(f"invalid identifier at data row {number}")
    return value

def input_rows(path, p, key):
    raw=read_bounded(path,MAX_BYTES)
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""),strict=True)
    header=next(reader,None)
    if not header or len(header)>1024 or len(set(header))!=len(header) or any(not c or c!=c.strip() for c in header):
        raise Invalid("invalid or duplicate CSV header")
    required=[p["id"],p["split"],*p["freeze"]]
    if p["group"] is not None:
        required.append(p["group"])
    if not set(required).issubset(header):
        raise Invalid("CSV is missing configured columns")
    ix={c:header.index(c) for c in required}
    result=[]
    for n,row in enumerate(reader,1):
        if n>MAX_ROWS:
            raise Invalid("input exceeds row limit")
        if len(row)!=len(header):
            raise Invalid(f"invalid column count at data row {n}")
        split=row[ix[p["split"]]]
        if split not in ("train","validation","test"):
            raise Invalid(f"unknown split at data row {n}")
        ident=fingerprint(key,"id",identity(row[ix[p["id"]]],n))
        grp=fingerprint(key,"group",identity(row[ix[p["group"]]],n)) if p["group"] is not None else ""
        frozen=fingerprint(key,"frozen",[row[ix[c]] for c in p["freeze"]]) if p["freeze"] and split=="test" else ""
        result.append((n,ident,split,grp,frozen))
    return result

def indexed_history(db, rows, values):
    """Retrieve only candidate keys in bounded SQL batches.

    All history consistency checks remain separate and cover the whole ledger.
    Each query uses a fixed internal SELECT and parameterized keys.
    """
    keys = iter(values)
    while batch := list(islice(keys, 500)):
        placeholders = ",".join("?" for _ in batch)
        yield from db.execute(rows.format(placeholders), batch)


def evaluate(db,rows,allow_change,policy):
    seen={}; grp_seen={}; test_ids=set(); counts=Counter()
    findings={}
    def add(code,number=None,amount=1):
        item=findings.setdefault(code,{"code":code,"count":0,"sample_data_rows":[]})
        item["count"]+=amount
        if number is not None and len(item["sample_data_rows"])<MAX_SAMPLES:
            item["sample_data_rows"].append(number)
    versions=db.execute("SELECT count(*) FROM versions").fetchone()[0]
    prior_count=db.execute("SELECT count(*) FROM entities").fetchone()[0]
    group_count=db.execute("SELECT count(*) FROM groups_seen").fetchone()[0]
    if versions>MAX_VERSIONS or prior_count>MAX_HISTORY or group_count>MAX_HISTORY:
        raise Invalid("ledger exceeds supported history size")
    previous=set(x[0] for x in db.execute("SELECT id FROM current_test"))
    baseline=versions==0
    # Full refreshes benefit from one sequential scan; small refreshes use
    # indexed lookups so Python memory and decoding scale with candidate size.
    # Row count is an upper bound on distinct keys and avoids building a
    # redundant set for the common full refresh case.
    full_scan=len(rows)*2>=prior_count
    if not full_scan:
        groups={g for _,_,_,g,_ in rows if g}
        full_scan=group_count>0 and len(groups)*2>=group_count
    if full_scan:
        historical={i:(r,g,f) for i,r,g,f in db.execute("SELECT id,role,grp,frozen FROM entities")}
        histor_groups=dict(db.execute("SELECT grp,role FROM groups_seen"))
        missing_current=not all(historical.get(i,(None,))[0]=="test" for i in previous)
        inconsistent_group=any(g and histor_groups.get(g)!=role for role,g,_ in historical.values())
    else:
        ids={i for _,i,_,_,_ in rows}
        missing_current=db.execute("""
            SELECT 1 FROM current_test c LEFT JOIN entities e ON c.id=e.id
            WHERE e.id IS NULL OR e.role <> 'test' LIMIT 1
        """).fetchone()
        inconsistent_group=db.execute("""
            SELECT 1 FROM entities e LEFT JOIN groups_seen g ON e.grp=g.grp
            WHERE e.grp <> '' AND (g.grp IS NULL OR g.role <> e.role) LIMIT 1
        """).fetchone()
        historical={i:(r,g,f) for i,r,g,f in indexed_history(
            db,"SELECT id,role,grp,frozen FROM entities WHERE id IN ({})",ids)}
        histor_groups=dict(indexed_history(
            db,"SELECT grp,role FROM groups_seen WHERE grp IN ({})",groups))
    if not baseline:
        last=db.execute("SELECT test FROM versions ORDER BY rowid DESC LIMIT 1").fetchone()
        if last is None or last[0]!=len(previous) or missing_current:
            raise Invalid("inconsistent ledger holdout membership")
    if inconsistent_group:
        raise Invalid("inconsistent ledger group history")
    if baseline and (prior_count or group_count or previous):
        raise Invalid("nonempty history without recorded revision")
    for n,i,s,g,f in rows:
        counts[s]+=1
        role="test" if s=="test" else "exposed"
        if i in seen:
            add("duplicate_id",n)
        else:
            seen[i]=(role,g,f)
        if s=="test":
            test_ids.add(i)
        if g:
            if g in grp_seen and grp_seen[g]!=role:
                add("current_group_crossing",n)
            else:
                grp_seen[g]=role
            if g in histor_groups and histor_groups[g]!=role:
                add("historical_group_crossing",n)
        if i in historical:
            oldrole,oldgrp,oldfrozen=historical[i]
            if oldrole!=role:
                add("historical_id_crossing",n)
            if oldgrp!=g:
                add("id_group_changed",n)
            if oldrole==role=="test" and oldfrozen!=f:
                add("test_content_changed",n)
    if not counts["train"] or not counts["test"]:
        add("missing_required_split",amount=int(not counts["train"])+int(not counts["test"]))
    added=len(test_ids-previous)
    removed=len(previous-test_ids)
    if not baseline and (added or removed) and not allow_change:
        add("holdout_membership_changed",amount=added+removed)
    if prior_count+len(seen.keys()-historical.keys())>MAX_HISTORY or group_count+len(grp_seen.keys()-histor_groups.keys())>MAX_HISTORY:
        raise Invalid("candidate exceeds supported history size")
    report={"schema_version":1,"status":"blocked" if findings else ("baseline_candidate" if baseline else "pass"),
            "recorded_revisions":versions,"group_check":policy["group"] is not None,
            "frozen_columns":len(policy["freeze"]),
            "rows":{s:counts[s] for s in ("train","validation","test")},
            "holdout_change":{"added":added,"removed":removed},
            "holdout_change_allowed":allow_change,
            "findings":sorted(findings.values(),key=lambda x:x["code"])}
    return report,seen,grp_seen,test_ids

def check_or_record(args):
    key=load_key(args.key)
    record=args.action=="record"
    with closing(db_connect(args.ledger,"rw" if record else "ro")) as db:
        db.execute("BEGIN IMMEDIATE" if record else "BEGIN")
        policy=load_policy(db,key)
        if record and db.execute("SELECT 1 FROM versions WHERE revision=?",(args.revision,)).fetchone():
            raise Invalid("revision already recorded")
        rows=input_rows(args.csv,policy,key)
        report,seen,groups,test_ids=evaluate(db,rows,args.allow_holdout_change,policy)
        if report["status"]=="blocked":
            return report,1
        if record:
            if report["recorded_revisions"]>=MAX_VERSIONS:
                raise Invalid("ledger revision limit reached")
            db.executemany("INSERT OR IGNORE INTO entities VALUES (?,?,?,?)",((i,*v) for i,v in seen.items()))
            db.executemany("INSERT OR IGNORE INTO groups_seen VALUES (?,?)",groups.items())
            db.execute("DELETE FROM current_test")
            db.executemany("INSERT INTO current_test VALUES (?)",((i,) for i in test_ids))
            c=report["rows"]; d=report["holdout_change"]
            db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?)",(args.revision,datetime.now(timezone.utc).isoformat(),c["train"],c["validation"],c["test"],d["added"],d["removed"]))
            db.commit()
            report["status"]="recorded"
            report["revision"]=args.revision
            report["recorded_revisions"]+=1
        return report,0

def history(args):
    key=load_key(args.key)
    with closing(db_connect(args.ledger,"ro")) as db:
        db.execute("BEGIN")
        policy=load_policy(db,key)
        count=db.execute("SELECT count(*) FROM versions").fetchone()[0]
        if count>MAX_VERSIONS:
            raise Invalid("ledger exceeds supported history size")
        cur=db.execute("SELECT revision,at,train,validation,test,added,removed FROM versions ORDER BY rowid")
        cols=[c[0] for c in cur.description]
        return {"status":"history","group_check":policy["group"] is not None,
                "frozen_columns":len(policy["freeze"]),
                "versions":[dict(zip(cols,r)) for r in cur]}

def revision(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}",value):
        raise argparse.ArgumentTypeError("revision must be 1–80 ASCII letters, numbers, dots, hyphens or underscores")
    return value

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version",action="version",version=__version__)
    sub=p.add_subparsers(dest="action",required=True)
    k=sub.add_parser("keygen",help="create new random 32-byte key; do not overwrite")
    k.add_argument("--key",required=True,type=Path)
    for name in ("init","check","record","history"):
        s=sub.add_parser(name)
        s.add_argument("--ledger",required=True,type=Path)
        s.add_argument("--key",required=True,type=Path)
        if name=="init":
            s.add_argument("--id-column",default="id")
            s.add_argument("--split-column",default="split")
            s.add_argument("--group-column")
            s.add_argument("--freeze-column",action="append")
        if name in ("check","record"):
            s.add_argument("--csv",required=True,type=Path)
            s.add_argument("--allow-holdout-change",action="store_true",help="allow reviewed test additions/removals, never cross-exposure")
        if name=="record":
            s.add_argument("--revision",required=True,type=revision)
    return p

def main(argv=None):
    args=parser().parse_args(argv)
    try:
        if args.action=="keygen":
            result=keygen(args.key)
        elif args.action=="init":
            result=init(args)
        elif args.action=="history":
            result=history(args)
        else:
            result,code=check_or_record(args)
            emit(result)
            return code
        emit(result)
        return 0
    except Invalid as exc:
        emit({"status":"invalid","error":str(exc)})
    except (OSError,sqlite3.Error,UnicodeError,csv.Error,ValueError,TypeError,OverflowError):
        emit({"status":"invalid","error":"could not read, validate or update input/ledger; check file format, permissions, existing paths and available space"})
    return 2
