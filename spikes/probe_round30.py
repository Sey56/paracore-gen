#!/usr/bin/env python3
"""
Probe ROUND 30 — the three fixes from this round:
  1. Runtime error line numbers (WithEmitDebugInformation + DescribeRuntimeLocation)
  2. A failed run REPORTS what it already committed (the Tx ledger), on both channels
  3. Transaction granularity advisory on the REPL path (TransactionGranularityAdvisory)
  Plus: the double-wrap "Did you mean" fix.

⚠ R2 was rewritten 2026-12-05. It used to assert that the REPL's all-or-nothing envelope
  rolled a failed snippet's writes back. That envelope was retired the same day
  (`paracore/.workbuddy-ai/memory/RETIRED.md` R17): a Transact is the all-or-nothing unit,
  and one script must behave the same on the REPL and in a gallery. R2 now asserts that the
  committed write SURVIVES and is REPORTED — and restores the door's Comments itself, since
  nothing rolls it back any more.
"""
import sys, os, re, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__))))
import _harness

def run(code, label):
    t = _harness.boot(start_watcher=False)
    return t.execute_dynamic_query(code, label)

results = []

def verdict(label, passed, detail=""):
    tag = "PASS" if passed else "FAIL"
    results.append((label, tag, detail))
    print(f"  {tag}  {label}  {detail[:100]}")

print("=== R1. Runtime error line number ===")
out = run('int a = 5;\nint b = 0;\nint c = a / b;\nreturn "c=" + c;', 'R1 divide-by-zero')
flat = " ".join(out.split())
verdict("R1a. divide-by-zero names the line",
        "at your line" in flat and "3" in flat,
        flat[:160])
verdict("R1b. the error type is still there",
        "divide by zero" in flat.lower(),
        flat[:120])

print("\n=== R2. A failed run REPORTS its committed writes ===")
# First snapshot the door's Comments — this probe now has to restore it itself.
snap = run(r'''
var d = GetElements<FamilyInstance>("Doors").FirstOrDefault();
return d == null ? "NO DOORS" : d.GetStr("Comments");
''', 'R2 snapshot')
original = snap.strip()
print("  door Comments before:", repr(original)[:60])

# Write + throw — the Transact commits on its own, and the ledger must say so.
out = run(r'''
var d = GetElements<FamilyInstance>("Doors").FirstOrDefault();
d.SetVal("Comments", "ENVELOPE-TEST");
throw new Exception("deliberate failure AFTER write");
''', 'R2 write+throw')
flat = " ".join(out.split())
verdict("R2a. failure is reported",
        "deliberate failure" in flat,
        flat[:120])
verdict("R2b. committed work is REPORTED, not silently undone",
        "COMMITTED WORK REMAINS" in flat and "STILL IN THE MODEL" in flat,
        flat[:200])

# Verify the write is STILL there: a Transact is all-or-nothing on its OWN.
after = run(r'''
var d = GetElements<FamilyInstance>("Doors").FirstOrDefault();
return d == null ? "NO DOORS" : d.GetStr("Comments");
''', 'R2 verify')
print("  door Comments after:", repr(after.strip())[:60])
verdict("R2c. the committed write survived the failure",
        "ENVELOPE-TEST" in after,
        f"before={original[:30]} after={after.strip()[:30]}")

# ⚠ Restore explicitly. There is no envelope now, so a failing verdict above must not leave
#   "ENVELOPE-TEST" on a real door in the operator's model.
if original and original != "NO DOORS":
    restore = ('var d = GetElements<FamilyInstance>("Doors").FirstOrDefault();\n'
               'if (d != null) d.SetVal("Comments", ' + json.dumps(original) + ');')
    run(restore, 'R2 restore')

print("\n=== R3. Transaction granularity advisory on REPL path ===")
out = run(r'''
foreach (var w in GetElements("Walls")) { w.SetVal("Comments", "GRAN-TEST"); }
return "ok";
''', 'R3 loop-write')
flat = " ".join(out.split())
verdict("R3a. advisory fires for loop write without Transact",
        "TRANSACTION GRANULARITY" in flat,
        flat[:160])
verdict("R3b. advisory names the line",
        "line " in flat,
        flat[:120])

# Restore
run(r'foreach (var w in GetElements("Walls")) { w.SetVal("Comments", ""); }', 'R3 restore')

# False positive must NOT fire
out2 = run(r'''
var n = 0;
foreach (var w in GetElements("Walls")) { n++; }
GetElements("Walls").First().SetVal("Comments", "FP-TEST");
return "n=" + n;
''', 'R3 false-positive check')
flat2 = " ".join(out2.split())
verdict("R3c. NO advisory for read-only loop + write OUTSIDE it",
        "TRANSACTION GRANULARITY" not in flat2,
        flat2[:120])
# Clean up
run(r'GetElements("Walls").First().SetVal("Comments", "");', 'R3 cleanup FP')

print("\n=== R4. Double-wrap 'Did you mean' fix ===")
out = run(r'GetElements("Walls").First().SetVal("Fire Raitng", "x");', 'R4 typo')
flat = " ".join(out.split())
# The OLD bug: Did you mean " Did you mean "Fire Rating"?"?
# The FIX: Did you mean "Fire Rating"?  (single)
has_double = 'Did you mean " Did you mean' in flat
has_single = 'Did you mean "Fire Rating"' in flat and 'Did you mean " Did you mean' not in flat
verdict("R4a. suggestion is NOT double-wrapped",
        not has_double,
        flat[:160])
verdict("R4b. suggestion IS present (single wrap)",
        has_single,
        flat[:120])

print("\n=== SUMMARY ===")
passed = sum(1 for _, t, _ in results if t == "PASS")
failed = sum(1 for _, t, _ in results if t == "FAIL")
print(f"{passed} passed, {failed} failed, {len(results)} total")
if failed:
    print("\nFAILURES:")
    for label, tag, detail in results:
        if tag == "FAIL":
            print(f"  {label}: {detail[:200]}")
