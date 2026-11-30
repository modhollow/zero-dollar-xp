#!/usr/bin/env python3
"""The exact inputs of a release's zone guides (generator/zones/inputs.lock), so that the release can be rebuilt
byte for byte, and a check of a build's inputs against them.

usage:
  inputs_lock.py write   <lock> <build-out-dir> <questiedb-dir>
      after the release build: take the inputs generate.py recorded in <build-out-dir>/report.json (every file it read,
      with its SHA-1, and the add-on versions), add the QuestieDB .toc the database was decoded from, decode.py,
      flowsim.py, build.sh and the cbor2 version, and write the lock
  inputs_lock.py check   <lock> <data-dir> <questiedb-dir> <questie-dir> <rxpguides-dir>
      before a build: hash the files the lock names and list every difference (exit 1 if there is one)
  inputs_lock.py compare <lock> <build-out-dir>
      after a build: compare the inputs that build recorded with the lock, including files it read that the lock lacks

Files are named <folder>/<path inside it> (generator/, db/, QuestieDB/, Questie/, RXPGuides/), as in report.json, so a
lock written on one computer checks on another. The generator's own files are hashed with LF line ends. Add-on
version numbers alone are not enough: QuestieDB ships new data under the same version number.
"""
import hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRA_GENERATOR = ("decode.py", "flowsim.py", "build.sh")


def sha(path, text=False):
    with open(path, "rb") as f: b = f.read()
    return hashlib.sha1(b.replace(b"\r\n", b"\n") if text else b).hexdigest()[:12]


def toc_version(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return next((m.group(1) for m in (re.match(r"##\s*Version:\s*(\S+)", l) for l in f) if m), None)
    except OSError:
        return None


def tool_versions():
    v = {"python": "%d.%d" % sys.version_info[:2]}
    try:
        import importlib.metadata as md
        v["cbor2"] = md.version("cbor2")
    except Exception:
        v["cbor2"] = None
    return v


def load(path):
    with open(path, encoding="utf-8") as f: return json.load(f)


def diff(old, new, what):
    out = []
    for k in sorted(set(old) | set(new)):
        if old.get(k) != new.get(k):
            out.append(f"  {what}{k}: {old.get(k, 'not in the lock')} -> {new.get(k, 'not found')}")
    return out


def report(lines, lock):
    if lines:
        print(f"The inputs differ from {os.path.basename(lock)}; the guides will differ from the release's:\n" + "\n".join(lines))
        sys.exit(1)
    print(f"Inputs match {os.path.basename(lock)}.")


def main():
    a = sys.argv[1:]
    if a[:1] == ["write"] and len(a) == 4:
        lock, out, qdb = a[1:]
        inp = load(os.path.join(out, "report.json"))["inputs"]
        files = dict(inp["files"])
        files["QuestieDB/QuestieDB_Forever.toc"] = sha(os.path.join(qdb, "QuestieDB_Forever.toc"))
        for n in EXTRA_GENERATOR: files["generator/" + n] = sha(os.path.join(HERE, n), text=True)
        data = dict(files=dict(sorted(files.items())), versions=dict(inp.get("versions") or {}, **tool_versions()))
        with open(lock, "w", encoding="utf-8", newline="\n") as f: json.dump(data, f, indent=1); f.write("\n")
        print(f"{lock}: {len(files)} files, versions {data['versions']}")
    elif a[:1] == ["check"] and len(a) == 6:
        lock, db, qdb, qst, rxp = a[1:]
        old = load(lock)
        roots = {"generator": HERE, "db": db, "QuestieDB": qdb, "Questie": qst, "RXPGuides": rxp}
        now = {}
        for k in old["files"]:
            top, _, rel = k.partition("/")
            if top not in roots: continue                          # a file given to that build by hand (CZG_PLAN, ...)
            p = os.path.join(roots[top], *rel.split("/"))
            now[k] = sha(p, text=(top == "generator")) if os.path.isfile(p) else "missing"
        versions = dict(QuestieDB=toc_version(os.path.join(qdb, "QuestieDB_Forever.toc")),
                        Questie=toc_version(os.path.join(qst, "Questie_Forever.toc")),
                        RXPGuides=toc_version(os.path.join(rxp, "RXPGuides.toc")), **tool_versions())
        report(diff({k: v for k, v in old["files"].items() if k in now}, now, "") + diff(old["versions"], versions, "version of "), lock)
    elif a[:1] == ["compare"] and len(a) == 3:
        lock, out = a[1:]
        old, inp = load(lock), load(os.path.join(out, "report.json"))["inputs"]
        if "files" not in inp: sys.exit(f"{out}/report.json lists no input files (made by an older generator)")
        added = {"QuestieDB/QuestieDB_Forever.toc"} | {"generator/" + n for n in EXTRA_GENERATOR}      # not read by generate.py
        mine = {k: v for k, v in old["files"].items() if k not in added}
        vers = {k: v for k, v in old["versions"].items() if k in ("QuestieDB", "Questie", "RXPGuides")}
        report(diff(mine, inp["files"], "") + diff(vers, inp.get("versions") or {}, "version of "), lock)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
