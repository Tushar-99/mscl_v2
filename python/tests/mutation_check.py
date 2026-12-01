"""Mutation check of the differential harness: each bug injected into the Python reference engine must make its
output differ from the Rust engine on the same stream (otherwise the differential test could pass vacuously).
Usage (from mscl_v2/): python3 python/tests/mutation_check.py"""
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
import mscl_v2.ref_engine.engine as E

P = str(ROOT / "configs/profiles/nasdaq_equity.json")
stream = subprocess.run([str(ROOT / "target/release/mscl-gen"), "11", "50000"], check=True, capture_output=True, text=True).stdout
rust = [json.loads(l) for l in subprocess.run([str(ROOT / "target/release/mscl-run")], input=stream, check=True, capture_output=True, text=True).stdout.splitlines()]

def differs():
    py = list(E.run_jsonl(P, stream.splitlines()))
    return py != rust

assert not differs(), "baseline must agree"
orig_head, orig_exec, orig_onrep = E.RefEngine.head, E.RefEngine.executable, E.RefEngine.on_replace

def head_hidden_first(self, side, price):                    # mutation 1: hidden ranks before displayed
    for q in reversed(self.levels[side][price]):
        if q: return q[0]
E.RefEngine.head = head_hidden_first; print("hidden-before-displayed detected:", differs()); E.RefEngine.head = orig_head

def exec_displayed_only(self, side, limit):                  # mutation 2: FOK ignores hidden interest
    o = self.opp(side); tot = 0
    for p in self.prices_from_best(o):
        if not self.crosses(side, limit, p): break
        for q in self.levels[o][p]: tot += sum(self.orders[i].disp for i in q)
    return tot
E.RefEngine.executable = exec_displayed_only; print("FOK-ignores-hidden detected:", differs()); E.RefEngine.executable = orig_exec

src = Path(E.__file__).read_text().replace("                    q_list.remove(rid)\n                    q_list.append(rid)\n", ""); assert "q_list.append(rid)" not in src
ns = {}; exec(compile(src, "mut3", "exec"), ns)
py = []
eng = ns["RefEngine"](ns["Profile"].from_json(P))
for line in stream.splitlines():
    m = json.loads(line); py.extend(eng.process(m["ts"], m["msg"]))
print("refresh-keeps-priority detected:", py != rust)
