from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import yaml

from paperaudit.ui import make_handler


def test_ui_pages_and_decision(tmp_path):
    run = tmp_path / "work" / "main"
    run.mkdir(parents=True)
    (run / "findings.json").write_text(json.dumps({"findings": [{
        "finding_id": "F-1", "detector": "x.v1", "severity": "major", "status": "candidate",
        "observed": "<script>alert(1)</script>", "anchors": [{"locator": "Table 1"}]}]}))
    inv = tmp_path / "investigate"
    inv.mkdir()
    (inv / "candidates.yaml").write_text(yaml.safe_dump(
        {"budget": 1, "candidates": [{"doi": "10.5555/a"}, {"doi": "10.5555/b"}]}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(tmp_path))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        body = urllib.request.urlopen(base + "/run/main").read().decode()
        assert "&lt;script&gt;" in body and "<script>alert" not in body
        data = urllib.parse.urlencode({"decision": "false_positive", "note": "ok"}).encode()
        urllib.request.urlopen(base + "/decide/main/F-1", data=data).read()
        line = json.loads((run / "review_decision.jsonl").read_text().splitlines()[0])
        assert line["finding"] == "F-1" and line["decision"] == "false_positive"
        over = urllib.parse.urlencode({"s0": "on", "s1": "on"}).encode()
        assert "budget is 1" in urllib.request.urlopen(base + "/candidates", data=over).read().decode()
        assert urllib.request.urlopen(base + "/").status == 200
    finally:
        srv.shutdown()
