import csv
import hashlib
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_order_pack as mop  # noqa: E402


def git(root, *a):
    subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)


@pytest.fixture
def tree(tmp_path):
    r = tmp_path
    git(r, "init", "-q")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    fab = r / "hardware/rev2/fab"
    fab.mkdir(parents=True)
    (fab / "opensfp_rev2_gerbers.zip").write_bytes(b"PK-gerbers")
    with open(fab / "bom_jlc.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        w.writerow(["100n", "C1,C2", "0402", "C1525"])
        w.writerow(["IC", "U1", "QFN", "C1"])
    with open(fab / "cpl_jlc.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for d in ("C1", "C2", "U1"):
            w.writerow([d, "1mm", "1mm", "Top", "0"])
    (fab / "order_settings.json").write_text(json.dumps({"layers": 6, "stackup": "JLC06161H-3313", "via_in_pad": True,
                                                         "finish": "ENIG", "qty": 5, "assembly_side": "top", "xray": True}))
    (fab / "opensfp_rev2.step").write_text("ISO-10303-21;")
    (r / "fpga/rev2/build/product").mkdir(parents=True)
    (r / "fpga/rev2/build/product/opensfp_rev2.fs").write_text("0101")
    (r / "firmware/rp2040/build").mkdir(parents=True)
    (r / "firmware/rp2040/build/opensfp_mgmt.uf2").write_bytes(b"UF2")
    (r / "software/opensfp-ctl/target/release").mkdir(parents=True)
    (r / "software/opensfp-ctl/target/release/opensfp-ctl").write_bytes(b"ELF")
    (r / "build").mkdir()
    (r / "build/stock.json").write_text(json.dumps({"problems": [], "lines": []}))
    (r / "hardware/rev2/README").write_text("x")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "init")
    return r


def run(tree, *extra):
    return mop.main(["--root", str(tree), *extra])


def test_manifest_hashes_match_files(tree):
    assert run(tree) == 0
    out = tree / "release/rev-a"
    man = (out / "MANIFEST.md").read_text()
    for name in ("opensfp_rev2_gerbers.zip", "bom_jlc.csv", "cpl_jlc.csv", "opensfp_rev2.fs", "opensfp_mgmt.uf2", "opensfp-ctl", "stock.json"):
        p = out / name
        assert p.exists(), name
        assert hashlib.sha256(p.read_bytes()).hexdigest() in man, name
    assert (out / "ORDER_SETTINGS.md").exists() and "JLC06161H-3313" in (out / "ORDER_SETTINGS.md").read_text()


def test_refuses_dirty_tree(tree, capsys):
    (tree / "hardware/rev2/README").write_text("changed")
    assert run(tree) == 1
    assert "uncommitted" in capsys.readouterr().out


def test_refuses_failed_stock(tree, capsys):
    (tree / "build/stock.json").write_text(json.dumps({"problems": ["C1: stock 3 < 6"], "lines": []}))
    assert run(tree) == 1
    assert "stock" in capsys.readouterr().out


def test_cpl_refdes_match_bom(tree, capsys):
    cpl = tree / "hardware/rev2/fab/cpl_jlc.csv"
    cpl.write_text(cpl.read_text().replace("U1,", "U9,"))
    git(tree, "commit", "-qam", "break cpl")
    assert run(tree) == 1
    out = capsys.readouterr().out
    assert "U1" in out and "U9" in out


def test_missing_input_refused(tree, capsys):
    os.remove(tree / "firmware/rp2040/build/opensfp_mgmt.uf2")
    assert run(tree) == 1
    assert "opensfp_mgmt.uf2" in capsys.readouterr().out
