"""Offline tests for tools/jlc_stock.py using recorded-shape JSON fixtures (shape from the live
selectSmtComponentList endpoint)."""
import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jlc_stock  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "jlc_components.json")


def fetcher(code):
    data = json.load(open(FIX))
    return data.get(code)


def write_bom(tmp_path, rows):
    p = tmp_path / "bom.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        w.writerows(rows)
    return str(p)


def test_price_break_selection():
    tiers = [{"startNumber": 1, "endNumber": 9, "productPrice": 0.10},
             {"startNumber": 10, "endNumber": 99, "productPrice": 0.08},
             {"startNumber": 100, "endNumber": -1, "productPrice": 0.05}]
    assert jlc_stock.price_at(tiers, 5) == 0.10
    assert jlc_stock.price_at(tiers, 10) == 0.08
    assert jlc_stock.price_at(tiers, 100) == 0.05
    assert jlc_stock.price_at(tiers, 5000) == 0.05
    assert jlc_stock.price_at([], 10) is None


def test_low_stock_fails(tmp_path, capsys):
    bom = write_bom(tmp_path, [["100n", "C1,C2", "0402", "C1525"], ["LOWPART", "U1", "QFN", "C9999"]])
    rc = jlc_stock.main([bom, "--qty", "10", "--md", str(tmp_path / "p.md"), "--json", str(tmp_path / "s.json")],
                        fetch=fetcher)
    out = capsys.readouterr().out
    assert rc == 1
    assert "C9999" in out and "stock 8" in out  # 8 in stock, needs 10 boards x 1 x 1.2 = 12


def test_missing_lcsc_number_fails(tmp_path, capsys):
    bom = write_bom(tmp_path, [["mystery", "R1", "0402", ""]])
    assert jlc_stock.main([bom, "--qty", "5"], fetch=fetcher) == 1
    assert "R1" in capsys.readouterr().out


def test_all_good_returns_zero_and_totals(tmp_path):
    bom = write_bom(tmp_path, [["100n", "C1,C2", "0402", "C1525"]])
    md = tmp_path / "p.md"
    js = tmp_path / "s.json"
    rc = jlc_stock.main([bom, "--qty", "5,10", "--md", str(md), "--json", str(js)], fetch=fetcher)
    assert rc == 0
    data = json.load(open(js))
    line = data["lines"][0]
    assert line["per_board"] == 2 and line["library_type"] == "base"
    # qty 10 -> 20 parts -> tier starting at 10 ($0.0058 in fixture)
    assert abs(line["unit_price"]["10"] - 0.0058) < 1e-9
    assert abs(data["totals"]["10"]["parts"] - 0.0058 * 20) < 1e-6


def test_fee_lines_present(tmp_path):
    bom = write_bom(tmp_path, [["EXT", "U2", "SOT", "C7777"]])
    md = tmp_path / "p.md"
    jlc_stock.main([bom, "--qty", "5", "--md", str(md)], fetch=fetcher)
    text = md.read_text()
    assert "Extended part loading" in text and "X-ray" in text
    assert "UNVERIFIED" in text  # fee constants carry their verification status
