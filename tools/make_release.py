#!/usr/bin/env python3
"""Build the release zip (ZeroDollarXP.zip) from a checkout of this repository, the same bytes every time.

usage: python3 tools/make_release.py [--date YYYY-MM-DD] [--out ZeroDollarXP.zip] [--repo .] [--banned-file FILE]

Layout:
  ZeroDollarXP/
    Install.bat  Uninstall.bat  install.ps1  README.txt  LICENSE.txt  LICENSE-AdaptiveQuests.txt
    files/  CustomZoneGuides.lua  CustomDungeonGuides.lua  AdaptiveQuests.lua

Every entry gets the same timestamp (--date, default: the date of the last commit), Unix permissions 644 for
files and 755 for folders, and a fixed order, so two runs on the same commit give the same zip on any system.
Before writing, it checks what would break the installer or the guides:
  - Install.bat, Uninstall.bat and README.txt use CRLF line endings only;
  - install.ps1 is plain ASCII (Windows PowerShell 5.1 reads a file without a byte order mark as ANSI);
  - CustomZoneGuides.lua uses CRLF only, the other two .lua files LF only (as the generators write them);
  - the date in README.txt ("This build is from ...") is the zip's date;
  - none of the files holds a Windows user or project path, nor (with --banned-file, a private list kept out of
    the repository) any of the words in that list; game names in ALLOWED are skipped.
Prints the SHA-256 of the zip, for the release notes.
"""
import argparse, hashlib, os, re, subprocess, sys, zipfile

LAYOUT = [  # (path in the zip, path in the repository, expected line endings)
    ("ZeroDollarXP/Install.bat", "installer/Install.bat", "crlf"),
    ("ZeroDollarXP/LICENSE-AdaptiveQuests.txt", "addon/LICENSE-AdaptiveQuests.md", "lf"),
    ("ZeroDollarXP/LICENSE.txt", "LICENSE", "lf"),
    ("ZeroDollarXP/README.txt", "installer/README.txt", "crlf"),
    ("ZeroDollarXP/Uninstall.bat", "installer/Uninstall.bat", "crlf"),
    ("ZeroDollarXP/files/AdaptiveQuests.lua", "addon/AdaptiveQuests.lua", "lf"),
    ("ZeroDollarXP/files/CustomDungeonGuides.lua", "addon/CustomDungeonGuides.lua", "lf"),
    ("ZeroDollarXP/files/CustomZoneGuides.lua", "addon/CustomZoneGuides.lua", "crlf"),
    ("ZeroDollarXP/install.ps1", "installer/install.ps1", "lf"),
]
LOCAL_PATH = re.compile(rb"[A-Za-z]:\\(Projects|Users)\\", re.I)
# Quest and NPC names in the guides that a word list may match by accident.
ALLOWED = (b"Atal'ai", b"The Active Agent", b"Deathstalker Agent", b"Dark Iron Agent")
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def last_commit_date(repo):
    try:
        out = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%cs"], capture_output=True, text=True, check=True).stdout.strip()
        return out or None
    except (OSError, subprocess.CalledProcessError):
        return None


def check(name, data, eol, extra=None):
    problems = []
    crlf = data.count(b"\r\n"); lf = data.count(b"\n") - crlf
    if eol == "crlf" and lf: problems.append(f"{name}: {lf} line(s) end in LF only, CRLF expected")
    if eol == "lf" and crlf: problems.append(f"{name}: {crlf} line(s) end in CRLF, LF expected")
    if data.startswith(b"\xef\xbb\xbf"): problems.append(f"{name}: starts with a byte order mark")
    if name.endswith(".ps1") and any(b > 0x7F for b in data): problems.append(f"{name}: not plain ASCII")
    for line_no, line in enumerate(data.split(b"\n"), 1):
        for a in ALLOWED: line = line.replace(a, b"")
        for rx in (LOCAL_PATH, extra):
            m = rx.search(line) if rx is not None else None
            if m: problems.append(f"{name}:{line_no}: '{m.group(0).decode('utf-8', 'replace')}'")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--date", help="YYYY-MM-DD for every entry (default: date of the last commit)")
    ap.add_argument("--out", default="ZeroDollarXP.zip")
    ap.add_argument("--banned-file", help="a private file (kept out of the repository) with more words to refuse, one per line")
    a = ap.parse_args()
    extra = None
    if a.banned_file:
        with open(a.banned_file, encoding="utf-8") as f: words = [w.strip() for w in f if w.strip()]
        if words: extra = re.compile(rb"\b(" + b"|".join(re.escape(w.encode()) for w in words) + rb")\b", re.I)
    date = a.date or last_commit_date(a.repo)
    if not date or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date): sys.exit("give --date YYYY-MM-DD (no git history found)")
    stamp = tuple(int(x) for x in date.split("-")) + (0, 0, 0)

    blobs, problems = {}, []
    for arc, src, eol in LAYOUT:
        p = os.path.join(a.repo, *src.split("/"))
        if not os.path.isfile(p): problems.append(f"missing {src}"); continue
        with open(p, "rb") as f: blobs[arc] = f.read()
        problems += check(src, blobs[arc], eol, extra)
    m = re.search(rb"This build is from (\d{1,2}) ([A-Z][a-z]+) (\d{4})", blobs.get("ZeroDollarXP/README.txt", b""))
    if not m:
        problems.append("installer/README.txt: no 'This build is from <day> <month> <year>' line")
    else:
        month = MONTHS.index(m.group(2).decode()) + 1 if m.group(2).decode() in MONTHS else 0
        if (int(m.group(3)), month, int(m.group(1))) != stamp[:3]:
            problems.append(f"installer/README.txt says '{m.group(0).decode()}', but the zip is dated {date}")
    if problems: sys.exit("not written:\n  " + "\n  ".join(problems))

    entries = sorted({"ZeroDollarXP/", "ZeroDollarXP/files/"} | set(blobs))
    tmp = a.out + ".tmp"
    with zipfile.ZipFile(tmp, "w") as z:
        for arc in entries:
            zi = zipfile.ZipInfo(arc, stamp)
            zi.create_system = 3                                    # Unix permissions, the same from any system
            if arc.endswith("/"):
                zi.external_attr = (0o40755 << 16) | 0x10
                z.writestr(zi, b"")
            else:
                zi.external_attr = 0o644 << 16
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, blobs[arc], compresslevel=9)
    os.replace(tmp, a.out)
    with open(a.out, "rb") as f: digest = hashlib.sha256(f.read()).hexdigest()
    print(f"{a.out}: {len(entries)} entries, dated {date}, sha256 {digest}")


if __name__ == "__main__":
    main()
