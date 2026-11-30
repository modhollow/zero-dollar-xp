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
# table fields: X-<entity>-<id>-<field>, in the order of the .toc (one pass over the store for all entities)
fields = collections.defaultdict(list)
for key in store:
    m = re.match(r'^X-(Quest|Npc|Object|Item)-(\d+)-(\d+)$', key)
    if m: fields[m.group(1)].append((int(m.group(2)), m.group(3), key))
stats, failed = {}, collections.Counter()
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
        out[i] = rec
    for i, field, key in fields[ent]:
        if i in out:
            v = get(key)
            if v:
                try: out[i][field] = dec(v)
                except Exception: failed[ent] += 1
    with open(f'{outdir}/{ent.lower()}.json', 'w', encoding='utf-8', newline='\n') as f: json.dump(out, f, default=str)
    stats[ent] = len(out)
print(stats)
if failed: print('fields that could not be decoded (left out):', dict(failed))
print('other keys:', collections.Counter(re.sub(r'\d+', 'N', k) for k in store if not re.match(r'X-(Quest|Npc|Object|Item)-', k)).most_common(8))
