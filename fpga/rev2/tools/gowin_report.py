#!/usr/bin/env python3
# Print the utilisation/timing parts of Gowin synthesis/P&R reports of a LiteX gateware directory.
# Usage: gowin_report.py <gateware_dir>. MIT License.
import glob, html, os, re, sys

def text(path):
    t = open(path, errors="replace").read()
    if path.endswith(".html"):
        t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"[ \t]+", " ", t)

def section(t, start, end, n=1800):
    i = t.rfind(start) if start == "Resource Utilization Summary" else t.find(start)
    if i < 0:
        return ""
    j = t.find(end, i + len(start)) if end else -1
    return re.sub(r"\n\s*\n+", "\n", t[i:(j if j > 0 else i + n)])

gw = sys.argv[1]
syn = glob.glob(os.path.join(gw, "impl/gwsynthesis/*_syn.rpt.html"))
pnr = glob.glob(os.path.join(gw, "impl/pnr/*.rpt.txt"))
tim = glob.glob(os.path.join(gw, "impl/pnr/*_tr_content.html"))
for p in syn:
    print("### synthesis", p); print(section(text(p), "Resource Utilization Summary", "Timing")[:1500])
for p in pnr:
    t = text(p)
    print("### pnr", p); print(section(t, "Resource Usage Summary", "I/O Bank Usage Summary")[:2500])
for p in tim[:1]:
    t = text(p)
    print("### timing", p)
    print(section(t, "Max Frequency Summary", "Total Negative Slack Summary").replace("\n", " | ")[:1500])
    print(section(t, "Total Negative Slack Summary", "Timing Details").replace("\n", " | ")[:1200])
