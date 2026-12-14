from __future__ import annotations

import json
import zipfile

from paperaudit.synth.export import export_package, verify_package


def test_package_manifest(tmp_path):
    run = tmp_path / "run1"
    (run / "report").mkdir(parents=True)
    (run / "findings.json").write_text(json.dumps({"findings": []}))
    (run / "report" / "REPORT.md").write_text("# report")
    pkg = export_package([run], tmp_path / "out.zip")
    assert verify_package(pkg) == []
    names = zipfile.ZipFile(pkg).namelist()
    assert {"run1/findings.json", "run1/report/REPORT.md", "MANIFEST.sha256",
            "NOTICE.txt"} <= set(names)
