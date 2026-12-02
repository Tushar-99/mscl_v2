"""Event logs and manifests from Python runs (PIO-1…PIO-9, reports/stage6_increment4.md)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

pa = pytest.importorskip("pyarrow")

import mscl_v2 as m  # noqa: E402
from mscl_v2 import io as mio  # noqa: E402
from twin_quoter import TwinQuoter  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CENTER = m.price(100)
T0 = m.OPEN_NS
KIND = {"Ack": "ack", "Reject": "reject", "Fill": "fill", "CancelAck": "cancel_ack",
        "CancelReject": "cancel_reject", "ReplaceAck": "replace_ack", "Expired": "expired"}


class Watcher:
    """MBO strategy that takes, quotes passively, cancels, logs, and records everything it was told."""

    def on_start(self, ctx):
        self.ctx = ctx
        self.reports, self.sent, self.passive = [], [], []
        ctx.set_timer(500_000, "t")

    def on_timer(self, t, tag):
        c = self.ctx
        ask, bid = c.book.best("S"), c.book.best("B")
        if ask:
            self.sent.append(("New", c.submit("B", 50, price=ask[0], tif="IOC")))
        if bid:
            cl = c.submit("S", 30, price=bid[0] + 300)
            self.sent.append(("New", cl))
            self.passive.append(cl)
        if len(self.passive) > 3:
            cl = self.passive.pop(0)
            c.cancel(cl)
            self.sent.append(("Cancel", cl))
        c.log(n_sent=len(self.sent), bid=bid[0] if bid else None)
        c.set_timer(2_000_000, "t")

    def on_execution_report(self, r):
        self.reports.append((self.ctx.now_ns, r.kind, r.cl_ord_id, r.order_id, r.qty, r.leaves, r.reason))

    def on_end(self):
        b = self.ctx.book
        self.final = (b.feed_seq, b.levels("B", 100_000), b.levels("S", 100_000))


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    d = tmp_path_factory.mktemp("pio") / "run"
    sim = m.Simulation(seed=4, run=1, hash=True, out_dir=str(d))
    sim.add_noise_background(10_000, CENTER)
    w = Watcher()
    ow = sim.add_strategy(w, "colo_typical", "mbo")
    tw = TwinQuoter(CENTER, 100)
    ot = sim.add_strategy(tw, "remote", "l1")
    sim.add_script([{"ts": T0 + m.NS_PER_S, "msg": {"type": "Session", "cmd": "Halt"}},
                    {"ts": T0 + m.NS_PER_S + 20_000_000, "msg": {"type": "Session", "cmd": "Resume"}}])
    sim.run_until(T0 + 3 * m.NS_PER_S)
    sim.finish()
    return {"dir": d, "sim": sim, "w": w, "ow": ow, "ot": ot}


def test_pio1_outputs_hash_and_manifest_identity(run):
    d, sim = run["dir"], run["sim"]
    man = mio.read_manifest(d)
    assert man == sim.manifest()
    assert mio.check_outputs(d) == 7  # six tables + strategy logs
    assert man["event_log_sha256"] == sim.log_hash()
    # the configuration hash is reproducible from Python (cross-language canonical JSON)
    assert mio.config_sha256(man["config"]) == man["config_sha256"]
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert man["code"]["commit"] == head and len(man["code"]["source_sha256"]) == 64
    assert man["config"]["python"]["version"].split()[0].count(".") == 2


def test_pio2_strategy_source_is_identified(run):
    comps = [c for c in mio.read_manifest(run["dir"])["config"]["components"] if c["kind"] == "python_strategy"]
    by_class = {c["class"]: c for c in comps}
    for cls, path in [("Watcher", Path(__file__)), ("TwinQuoter", Path(__file__).with_name("twin_quoter.py"))]:
        assert by_class[cls]["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert Path(by_class[cls]["source_file"]).resolve() == path.resolve()


def test_pio3_reports_table_equals_what_the_strategy_received(run):
    r = mio.load_run(run["dir"]).reports.to_pylist()
    mine = [(x["t"], KIND[x["kind"]], x["cl"], x["id"], x["qty"], x["leaves"], x["reason"])
            for x in r if x["owner"] == run["ow"]]
    assert len(mine) > 500 and mine == run["w"].reports


def test_pio4_actions_table_equals_what_the_strategy_sent(run):
    a = mio.load_run(run["dir"]).actions.to_pylist()
    mine = [(x["kind"], x["cl"]) for x in a if x["owner"] == run["ow"]]
    assert mine == run["w"].sent
    assert all(x["t_arrive"] >= x["t_sent"] >= x["t_local"] for x in a)


def test_pio5_book_rebuilt_from_the_log_equals_the_strategy_view(run):
    """Offline T-19: replaying the logged public events up to the strategy's last packet gives its exact view."""
    feed_seq, bids, asks = run["w"].final
    rr = mio.load_run(run["dir"])
    batches = {b["batch_id"]: b["arrival"] for b in rr.batches.to_pylist()}
    last_arrival = batches[feed_seq]
    orders = {}
    for e in rr.events.to_pylist():
        if e["arrival"] > last_arrival:
            break
        k = e["kind"]
        if k == "MdAdd":
            orders[e["id"]] = [e["side"], e["price"], e["qty"]]
        elif k in ("MdExecute", "MdReduce"):
            o = orders[e["id"]]
            o[2] -= e["qty"]
            if o[2] == 0:
                del orders[e["id"]]
        elif k == "MdDelete":
            del orders[e["id"]]
    lv = {"Buy": {}, "Sell": {}}
    for side, px, q in orders.values():
        t = lv[side].setdefault(px, [0, 0])
        t[0] += q
        t[1] += 1
    rb = sorted(((p, q, c) for p, (q, c) in lv["Buy"].items()), reverse=True)
    ra = sorted((p, q, c) for p, (q, c) in lv["Sell"].items())
    assert len(rb) + len(ra) > 5
    assert (rb, ra) == (bids, asks)


def test_pio6_deliveries_and_strategy_logs(run):
    rr = mio.load_run(run["dir"])
    st = run["sim"].stats()["agents"][run["ow"] - 1]["stats"]
    md = [x for x in rr.deliveries.to_pylist() if x["owner"] == run["ow"] and x["kind"] == "Md"]
    assert len(md) == st["md_packets"] and sum(x["n_msgs"] for x in md) == st["md_msgs"]
    logs = [x for x in rr.strategy_logs if x["owner"] == run["ow"]]
    want = [dict(x, owner=run["ow"]) for x in run["sim"].strategy_log(run["ow"])]
    assert logs == want and len(logs) > 1000


def test_pio7_rust_tools_verify_a_python_run(run):
    exe = ROOT / "target" / "release" / "mscl-log"
    if not exe.exists():
        pytest.skip("build mscl-log first: cargo build --release -p mscl-tools")
    v = json.loads(subprocess.run([str(exe), "verify", str(run["dir"])], capture_output=True, text=True,
                                  check=True).stdout)
    assert v["mismatches"] == 0 and v["events"] > 10_000
    c = json.loads(subprocess.run([str(exe), "check", str(run["dir"])], capture_output=True, text=True,
                                  check=True).stdout)
    assert c["files_ok"] == 7


def test_pio8_python_reads_a_rust_run(tmp_path):
    exe = ROOT / "target" / "release" / "mscl-sim"
    if not exe.exists():
        pytest.skip("build mscl-sim first")
    d = tmp_path / "rust_run"
    subprocess.run([str(exe), "7", "2", "5000", "2", "l1", "colo_fast", "--out", str(d)], check=True,
                   capture_output=True)
    rr = mio.load_run(d)
    rows = {o["name"]: o["rows"] for o in rr.manifest["outputs"]}
    for t in mio.TABLES:
        assert rr.table(t).num_rows == rows[t], t
    assert mio.check_outputs(d) == 6
    assert set(rr.events.column("kind").to_pylist()) >= {"Ack", "Fill", "MdAdd", "MdExecute", "MdDelete"}


def test_pio9_refuses_to_overwrite(tmp_path):
    d = tmp_path / "taken"
    d.mkdir()
    (d / "something").write_text("x")
    sim = m.Simulation(out_dir=str(d))
    sim.add_noise_background(100, CENTER)
    with pytest.raises(OSError, match="refusing to overwrite"):
        sim.run_until(T0 + 1)
