import csv
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

class CLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.key = self.root / "key"
        self.db = self.root / "ledger.sqlite"
        self.data = self.root / "data.csv"
        self.key.write_bytes(bytes(range(32)))
        if os.name != "nt":
            self.key.chmod(0o600)
        self.init()
    def run_cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, "-m", "splitchronicle", *map(str,args)], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, expected, f"{result.stdout}\n{result.stderr}")
        return json.loads(result.stdout)
    def init(self):
        self.run_cli("init", "--ledger", self.db, "--key", self.key, "--group-column", "group", "--freeze-column", "label")
    def rows(self, rows, header=("id","split","group","label")):
        with self.data.open("w", encoding="utf-8",newline="") as fh:
            w=csv.writer(fh); w.writerow(header);w.writerows(rows)
    def command(self, action, *args, expected=0):
        return self.run_cli(action,"--ledger",self.db,"--key",self.key,"--csv",self.data,*args,expected=expected)
    def baseline(self):
        self.rows([("alice","train","family1","0"),("bob","test","family2","1")])
        return self.command("record","--revision","v1")
    def codes(self, report):
        return {x["code"] for x in report["findings"]}
    def test_initial_record_and_read_only_check(self):
        self.assertEqual(self.baseline()["status"],"recorded")
        original=self.db.read_bytes()
        r=self.command("check")
        self.assertEqual(r["status"],"pass")
        self.assertEqual(original,self.db.read_bytes())
    def test_order_independent(self):
        self.baseline()
        self.rows([("bob","test","family2","1"),("alice","train","family1","0"),("charlie","train","family3","1")])
        self.assertEqual(self.command("record","--revision","v2")["status"],"recorded")
    def test_prior_test_into_training_after_absence(self):
        self.baseline()
        self.rows([("alice","train","family1","0"),("dave","test","family4","0")])
        self.command("record","--revision","v2","--allow-holdout-change")
        self.rows([("alice","train","family1","0"),("bob","train","family2","1"),("dave","test","family4","0")])
        self.assertIn("historical_id_crossing",self.codes(self.command("check",expected=1)))
    def test_prior_train_into_test(self):
        self.baseline()
        self.rows([("charlie","train","family3","0"),("alice","test","family1","0")])
        self.assertIn("historical_id_crossing",self.codes(self.command("check","--allow-holdout-change",expected=1)))
    def test_group_crossing_new_id(self):
        self.baseline()
        self.rows([("alice","train","family1","0"),("bob","test","family2","1"),("new","train","family2","0")])
        r=self.command("check",expected=1)
        self.assertIn("historical_group_crossing",self.codes(r))
        self.assertIn("current_group_crossing",self.codes(r))
    def test_group_change(self):
        self.baseline()
        self.rows([("alice","train","family3","0"),("bob","test","family2","1")])
        self.assertIn("id_group_changed",self.codes(self.command("check",expected=1)))
    def test_freeze_label(self):
        self.baseline()
        self.rows([("alice","train","family1","0"),("bob","test","family2","0")])
        self.assertIn("test_content_changed",self.codes(self.command("check",expected=1)))
    def test_freeze_membership(self):
        self.baseline()
        self.rows([("alice","train","family1","0"),("bob","test","family2","1"),("dave","test","family4","0")])
        self.assertIn("holdout_membership_changed",self.codes(self.command("check",expected=1)))
        r=self.command("check","--allow-holdout-change")
        self.assertEqual(r["holdout_change"],{"added":1,"removed":0})
    def test_rejected_record_does_not_advance(self):
        self.baseline()
        self.rows([("bob","train","family2","1"),("alice","test","family1","0")])
        self.command("record","--revision","v2","--allow-holdout-change",expected=1)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("select count(*) from versions").fetchone()[0],1)
    def test_duplicate_id(self):
        self.rows([("x","train","a","0"),("x","test","b","1")])
        self.assertIn("duplicate_id",self.codes(self.command("check",expected=1)))
    def test_validation_is_exposed(self):
        self.rows([("x","train","a","0"),("y","validation","b","1"),("z","test","c","1")])
        self.command("record","--revision","v1")
        self.rows([("x","train","a","0"),("y","test","b","1"),("z","test","c","1")])
        self.assertIn("historical_id_crossing",self.codes(self.command("check","--allow-holdout-change",expected=1)))
    def test_bad_header(self):
        self.rows([("x","train","a","0")],("id","split","group","group"))
        self.command("check",expected=2)
    def test_missing_group(self):
        self.rows([("x","train","","0"),("z","test","c","1")])
        self.command("check",expected=2)
    def test_missing_test(self):
        self.rows([("x","train","a","0")])
        self.assertIn("missing_required_split",self.codes(self.command("check",expected=1)))
    def test_wrong_key(self):
        self.baseline()
        self.key.write_bytes(b"x"*32)
        self.command("check",expected=2)
    def test_invalid_split(self):
        self.rows([("x","train","a","0"),("z","testing","c","1")])
        self.command("check",expected=2)
    def test_invalid_row_width(self):
        self.rows([("x","train","a","0","extra")])
        self.command("check",expected=2)
    def test_no_raw_identifiers(self):
        report=self.baseline()
        for value in ("alice","bob","family1","family2"):
            self.assertNotIn(value,json.dumps(report))
            self.assertNotIn(value.encode(), self.db.read_bytes())
    def test_keygen_no_overwrite(self):
        p=self.root / "newkey"
        self.run_cli("keygen","--key",p)
        original=p.read_bytes(); self.assertEqual(len(original),32)
        self.run_cli("keygen","--key",p,expected=2)
        self.assertEqual(p.read_bytes(),original)
    def test_init_no_overwrite(self):
        self.baseline()
        original=self.db.read_bytes()
        self.run_cli("init","--ledger",self.db,"--key",self.key,expected=2)
        self.assertEqual(self.db.read_bytes(),original)
    def test_reused_revision_rejected(self):
        self.baseline()
        self.command("record","--revision","v1",expected=2)
    def test_no_ledger_created_on_check(self):
        self.db.unlink()
        self.rows([("x","train","a","0"),("z","test","c","1")])
        self.command("check",expected=2)
        self.assertFalse(self.db.exists())
    def test_baseline_candidate(self):
        self.rows([("x","train","a","0"),("z","test","c","1")])
        self.assertEqual(self.command("check")["status"],"baseline_candidate")
    def test_history_only_approved_revisions(self):
        self.baseline()
        report=self.run_cli("history","--ledger",self.db,"--key",self.key)
        self.assertEqual([x["revision"] for x in report["versions"]],["v1"])
        self.assertEqual(report["versions"][0]["test"],1)
    def test_removed_holdout_content_still_frozen(self):
        self.baseline()
        self.rows([("alice","train","family1","0"),("dave","test","family4","0")])
        self.command("record","--revision","v2","--allow-holdout-change")
        self.rows([("alice","train","family1","0"),("bob","test","family2","0")])
        self.assertIn("test_content_changed",self.codes(self.command("check","--allow-holdout-change",expected=1)))
    def test_row_samples_bounded(self):
        self.baseline()
        self.rows([("alice","train","family1","0"),("bob","test","family2","1")]+[(f"new{i}","train","family2","0") for i in range(50)])
        r=self.command("check",expected=1)
        f=next(f for f in r["findings"] if f["code"]=="historical_group_crossing")
        self.assertEqual(f["count"],50)
        self.assertEqual(len(f["sample_data_rows"]),20)
    def test_invalid_utf8(self):
        self.data.write_bytes(b"\xff")
        self.command("check",expected=2)
    def test_invalid_policy_overlap(self):
        other=self.root/"other.sqlite"
        self.run_cli("init","--ledger",other,"--key",self.key,"--group-column","id",expected=2)
        self.assertFalse(other.exists())
    def test_no_group_policy(self):
        self.db.unlink()
        self.run_cli("init","--ledger",self.db,"--key",self.key)
        self.rows([("x","train"),("z","test")],("id","split"))
        r=self.command("record","--revision","v1")
        self.assertFalse(r["group_check"])
    def test_unicode_and_csv_quoting(self):
        self.rows([("കുട്ടി","train","a","0"),("β,χ","test","c","line 1\nline 2")])
        self.command("record","--revision","v1")
        self.assertEqual(self.command("check")["status"],"pass")
    def test_unsafe_key_mode(self):
        if os.name=="nt":
            self.skipTest("POSIX mode check")
        self.key.chmod(0o644)
        self.rows([("x","train","a","0"),("z","test","c","1")])
        self.command("check",expected=2)
    def test_concurrent_conflicting_records(self):
        self.baseline()
        self.rows([("alice","train","family1","0"),("bob","test","family2","1"),("charlie","train","family3","0")])
        other=self.root/"second.csv"
        other.write_text("id,split,group,label\nalice,train,family1,0\nbob,test,family2,1\ncharlie,test,family3,0\n",encoding="utf-8")
        base=[sys.executable,"-m","splitchronicle","record","--ledger",str(self.db),"--key",str(self.key),"--allow-holdout-change"]
        a=subprocess.Popen(base+["--csv",str(self.data),"--revision","v2"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        b=subprocess.Popen(base+["--csv",str(other),"--revision","v3"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        qa=a.communicate(timeout=30);qb=b.communicate(timeout=30)
        self.assertEqual(sorted([a.returncode,b.returncode]),[0,1],(qa,qb))
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("select count(*) from versions").fetchone()[0],2)
    def test_inconsistent_history_is_not_accepted(self):
        self.baseline()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM current_test")
        self.command("check",expected=2)
    def test_off_candidate_historical_group_inconsistency_still_rejected(self):
        self.baseline()
        self.rows([("charlie","train","family3","0"),("bob","test","family2","1")]+[(f"extra{i}","train",f"extra-family{i}","0") for i in range(20)])
        self.command("record","--revision","v2")
        self.rows([("charlie","train","family3","0"),("bob","test","family2","1")])
        from splitchronicle import fingerprint
        orphan=fingerprint(self.key.read_bytes(),"group","family1")
        # This group is not in the candidate, but whole-ledger consistency
        # still needs checking even with indexed candidate-only materialization.
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM groups_seen WHERE grp=?",(orphan,))
        self.command("check",expected=2)

    def test_many_candidate_keys_cross_query_chunks(self):
        rows=[(f"user{i}","train",f"family{i}","0") for i in range(1200)]
        rows.append(("holdout","test","holdout-family","1"))
        self.rows(rows)
        self.command("record","--revision","v1")
        self.assertEqual(self.command("check")["status"],"pass")
        self.rows(rows+[(f"additional{i}","train",f"additional-family{i}","0") for i in range(1600)])
        self.command("record","--revision","v2")
        rows[1000]=(rows[1000][0],"test",rows[1000][2],"0")
        self.rows(rows)
        self.assertIn("historical_id_crossing",self.codes(self.command("check",expected=1)))

    def test_fifo_is_rejected(self):
        if not hasattr(os,"mkfifo"):
            self.skipTest("no FIFO support")
        self.data.unlink(missing_ok=True)
        os.mkfifo(self.data)
        self.command("check",expected=2)
    def test_group_case_is_exact_documented(self):
        self.rows([("x","train","a","0"),("z","test","A","1")])
        self.assertEqual(self.command("check")["status"],"baseline_candidate")

if __name__=="__main__":
    unittest.main()
