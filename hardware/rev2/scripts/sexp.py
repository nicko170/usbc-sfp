"""Minimal KiCad S-expression parser/serialiser (MIT).

Quoted strings are returned as `Q` (a str subclass) so they stay distinct
from bare atoms when a tree is written back out.
"""
import re


class Q(str):
    """A quoted string token."""


_TOK = re.compile(r'\s*(\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+)')


def parse(text):
    text = re.sub(r"(?m)^\s*#.*$", "", text)   # .kicad_dru allows '#' comment lines
    stack = [[]]
    for m in _TOK.finditer(text):
        t = m.group(1)
        if t == "(":
            stack.append([])
        elif t == ")":
            node = stack.pop()
            stack[-1].append(node)
        elif t.startswith('"'):
            stack[-1].append(Q(re.sub(r"\\(.)", r"\1", t[1:-1])))
        else:
            stack[-1].append(t)
    return stack[0]


def dump(node, ind=0):
    if isinstance(node, Q):
        return '"' + node.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(node, (int, float)):
        return f"{node:.6g}" if isinstance(node, float) else str(node)
    if isinstance(node, str):
        return node
    if all(not isinstance(c, list) for c in node):
        return "(" + " ".join(dump(c) for c in node) + ")"
    pad = "\t" * (ind + 1)
    out = "(" + dump(node[0])
    for c in node[1:]:
        out += ("\n" + pad + dump(c, ind + 1)) if isinstance(c, list) else " " + dump(c)
    return out + "\n" + "\t" * ind + ")"


def kids(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def kid(node, key):
    k = kids(node, key)
    return k[0] if k else None


def walk(node, key):
    if isinstance(node, list):
        if node and node[0] == key:
            yield node
        for c in node:
            yield from walk(c, key)
