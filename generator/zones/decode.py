"""Decode QuestieDB's baked TOC metadata store (base64 + CBOR) into JSON. Read-only on the input."""
import sys, re, base64, zlib, json, cbor2, collections
toc, outdir = sys.argv[1], sys.argv[2]
store = {}
for line in open(toc, encoding='utf-8', errors='replace'):
    m = re.match(r'## (X-[^:]+): (.*)', line.rstrip('\r\n'))
    if m: store[m.group(1)] = m.group(2)
def get(key):
    v = store.get(key)
    if v is None: return None
    m = re.match(r'^~(\d+)~$', v)
    if m: v = ''.join(store[f'{key}-{i}'] for i in range(1, int(m.group(1)) + 1))
    return v
def fix(o):
    if isinstance(o, bytes): return o.decode('utf-8', 'replace')
    if isinstance(o, list): return [fix(x) for x in o]
    if isinstance(o, dict): return {(k.decode() if isinstance(k, bytes) else str(k)): fix(v) for k, v in o.items()}
    return o
def dec(v): return fix(cbor2.loads(base64.b64decode(v)))
stats = {}
for ent, n in (('Quest', 36), ('Npc', 15), ('Object', None), ('Item', None)):
    raw = get(f'X-{ent}-IDS')
    b = base64.b64decode(raw)
    try: ids = cbor2.loads(zlib.decompress(b))
    except zlib.error: ids = cbor2.loads(zlib.decompress(b, -15))
    out = {}
    for i in ids:
        s = get(f'X-{ent}-{i}-S')
        row = dec(s) if s else {}
        rec = {}
        if isinstance(row, dict):
            for k, v in row.items(): rec[str(k)] = v
        elif isinstance(row, list):
            for k, v in enumerate(row, 1):
                if v is not None: rec[str(k)] = v
        for key in store:
            pass
        out[i] = rec
    # table fields
    pref = f'X-{ent}-'
    for key in store:
        if key.startswith(pref):
            m = re.match(rf'^X-{ent}-(\d+)-(\d+)$', key)
            if m and int(m.group(1)) in out:
                v = get(key)
                if v and not re.match(r'^~\d+~$', store[key]) or v:
                    try: out[int(m.group(1))][m.group(2)] = dec(v)
                    except Exception: pass
    json.dump(out, open(f'{outdir}/{ent.lower()}.json', 'w'), default=str)
    stats[ent] = len(out)
print(stats)
print('other keys:', collections.Counter(re.sub(r'\d+', 'N', k) for k in store if not re.match(r'X-(Quest|Npc|Object|Item)-', k)).most_common(8))
