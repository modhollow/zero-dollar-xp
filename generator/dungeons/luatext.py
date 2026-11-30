"""Reads Lua table literals and simple assignments from text. Nothing in the text is executed."""
import re

# ------------------------------------------------------------------ tokenizer
TOK = re.compile(r'''
 (?P<ws>[ \t\r]+)
|(?P<nl>\n)
|(?P<lcomment>--\[(?P<lce>=*)\[.*?\](?P=lce)\])
|(?P<comment>--[^\n]*)
|(?P<lstr>\[(?P<lse>=*)\[(?P<lbody>.*?)\](?P=lse)\])
|(?P<num>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
|(?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')
|(?P<name>[A-Za-z_][A-Za-z0-9_]*)
|(?P<op>\.\.\.|\.\.|==|~=|<=|>=|[-+*/%^\#<>=(){}\[\];:,.])
''', re.S | re.X)
ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "\\": "\\", '"': '"', "'": "'", "\n": "\n"}
def unesc(s):
    if "\\" not in s: return s
    def rep(m):
        g = m.group(1)
        if g.isdigit(): return chr(int(g))
        return ESC.get(g, g)
    return re.sub(r"\\(\d{1,3}|.)", rep, s, flags=re.S)

def tokenize(src):
    toks, pos, n = [], 0, len(src)
    match = TOK.match
    while pos < n:
        m = match(src, pos)
        if not m: raise SyntaxError("cannot tokenize at %d: %r" % (pos, src[pos:pos + 40]))
        k = m.lastgroup
        pos = m.end()
        if k in ("ws", "nl", "comment", "lcomment", "lce", "lse"): continue
        if k == "num":
            t = m.group("num")
            v = int(t, 16) if t[:2] in ("0x", "0X") else (int(t) if t.isdigit() else float(t))
            toks.append(("num", v))
        elif k == "str": toks.append(("str", unesc(m.group("str")[1:-1])))
        elif k in ("lstr", "lbody"):
            b = m.group("lbody")
            if b.startswith("\n"): b = b[1:]
            toks.append(("str", b))
        elif k == "name": toks.append(("name", m.group("name")))
        else: toks.append(("op", m.group("op")))
    toks.append(("eof", None))
    return toks

# ------------------------------------------------------------------ expression reader
class Undef:
    """A name this reader does not know. Using one inside data is an error that gets reported."""
    def __init__(self, name): self.name = name
    def __repr__(self): return "<undef %s>" % self.name
class Unsupported(Exception): pass
class Func:
    def __init__(self, start, scope): self.start, self.scope = start, scope

KEYWORDS = {"and", "break", "do", "else", "elseif", "end", "false", "for", "function", "if", "in", "local", "nil",
            "not", "or", "repeat", "return", "then", "true", "until", "while"}
BIN = {"or": (1, 1), "and": (2, 2), "<": (3, 3), ">": (3, 3), "<=": (3, 3), ">=": (3, 3), "~=": (3, 3), "==": (3, 3),
       "..": (5, 4), "+": (6, 6), "-": (6, 6), "*": (7, 7), "/": (7, 7), "%": (7, 7), "^": (10, 9)}

class Scope(dict):
    def __init__(self, parent=None): super().__init__(); self.parent = parent
    def find(self, k):
        s = self
        while s is not None:
            if k in s: return s
            s = s.parent
        return None

class Reader:
    def __init__(self, toks, scope, varargs=()):
        self.t, self.i, self.scope, self.varargs = toks, 0, scope, varargs
        self.undef = set()
    def peek(self): return self.t[self.i]
    def accept(self, kind, val):
        k, v = self.t[self.i]
        if k == kind and v == val: self.i += 1; return True
        return False
    def expect(self, kind, val):
        if not self.accept(kind, val): raise SyntaxError("expected %r at token %d, got %r" % (val, self.i, self.t[self.i - 2:self.i + 3]))

    def expr(self, limit=0):
        k, v = self.t[self.i]
        if k == "op" and v == "-":
            self.i += 1; x = self.expr(8); left = -x if isinstance(x, (int, float)) else Undef("neg")
        elif k == "name" and v == "not":
            self.i += 1; x = self.expr(8); left = (x is None or x is False)
        elif k == "op" and v == "#":
            self.i += 1; x = self.expr(8); left = seqlen(x) if isinstance(x, dict) else (len(x) if isinstance(x, str) else Undef("len"))
        else:
            left = self.simple()
        while True:
            k, v = self.t[self.i]
            pr = BIN.get(v) if (k == "op" or (k == "name" and v in ("and", "or"))) else None
            if not pr or pr[0] <= limit: break
            self.i += 1
            right = self.expr(pr[1])
            left = self.binop(v, left, right)
        return left

    def binop(self, op, a, b):
        if op == "or": return a if (a is not None and a is not False) else b
        if op == "and": return b if (a is not None and a is not False) else a
        if isinstance(a, Undef) or isinstance(b, Undef): return Undef("op")
        try:
            if op == "+": return a + b
            if op == "-": return a - b
            if op == "*": return a * b
            if op == "/": return a / b
            if op == "%": return a % b
            if op == "^": return a ** b
            if op == "..": return lua_str(a) + lua_str(b)
            if op == "==": return a == b
            if op == "~=": return a != b
            if op == "<": return a < b
            if op == ">": return a > b
            if op == "<=": return a <= b
            if op == ">=": return a >= b
        except TypeError:
            return Undef("op")
        raise Unsupported(op)

    def simple(self):
        k, v = self.t[self.i]
        if k == "num" or k == "str": self.i += 1; return v
        if k == "name":
            if v == "nil": self.i += 1; return None
            if v == "true": self.i += 1; return True
            if v == "false": self.i += 1; return False
            if v == "function":
                self.i += 1
                return self.funcbody()
        if k == "op" and v == "{": return self.table()
        if k == "op" and v == "...":
            self.i += 1
            return self.varargs[0] if self.varargs else None
        return self.suffixed()[0]

    def table(self):
        self.expect("op", "{")
        d, n = {}, 0
        t = self.t
        while True:
            k, v = t[self.i]
            if k == "op" and v == "}": self.i += 1; break
            if k == "op" and v == "[":
                self.i += 1
                key = self.expr()
                self.expect("op", "]"); self.expect("op", "=")
                val = self.expr()
                if isinstance(key, Undef): self.undef.add("key:" + key.name)
                elif val is not None: d[int(key) if isinstance(key, float) and key.is_integer() else key] = val
            elif k == "name" and v not in KEYWORDS and t[self.i + 1] == ("op", "="):
                self.i += 2
                val = self.expr()
                if val is not None: d[v] = val
            else:
                val = self.expr()
                n += 1
                if val is not None: d[n] = val
            k, v = t[self.i]
            if k == "op" and (v == "," or v == ";"): self.i += 1
            elif not (k == "op" and v == "}"): raise SyntaxError("table: unexpected %r near token %d %r" % ((k, v), self.i, t[self.i - 6:self.i + 2]))
        return d

    def args(self):
        k, v = self.t[self.i]
        if k == "str": self.i += 1; return [v]
        if k == "op" and v == "{": return [self.table()]
        self.expect("op", "(")
        out = []
        if not self.accept("op", ")"):
            while True:
                out.append(self.expr())
                if self.accept("op", ")"): break
                self.expect("op", ",")
        return out

    def suffixed(self):
        """Returns (value, container, key); container/key describe the last index step, for assignment."""
        k, v = self.t[self.i]
        cont = key = None
        if k == "name" and v not in KEYWORDS:
            self.i += 1
            s = self.scope.find(v)
            if s is None:
                val = Undef(v); self.undef.add(v)
            else: val = s[v]
            cont, key = (s if s is not None else self.scope), v
        elif k == "op" and v == "(":
            self.i += 1; val = self.expr(); self.expect("op", ")")
        else:
            raise SyntaxError("unexpected token %r at %d: %r" % ((k, v), self.i, self.t[max(0, self.i - 5):self.i + 3]))
        while True:
            k, v = self.t[self.i]
            if k == "op" and v == ".":
                name = self.t[self.i + 1][1]; self.i += 2
                cont, key = val, name
                val = index(val, name, self)
            elif k == "op" and v == "[":
                self.i += 1; ix = self.expr(); self.expect("op", "]")
                cont, key = val, ix
                val = index(val, ix, self)
            elif k == "op" and v == ":":
                name = self.t[self.i + 1][1]; self.i += 2
                a = self.args()
                f = index(val, name, self)
                val = f(val, *a) if callable(f) else Undef("call:" + str(name))
                cont = key = None
            elif (k == "op" and v in ("(", "{")) or k == "str":
                a = self.args()
                val = val(*a) if callable(val) else Undef("call")
                cont = key = None
            else: break
        return val, cont, key

    # ---- statements (only what data, enum and provider files use) ----
    def skip_block(self):
        """self.i is just after an opening keyword (function/if/do/repeat or for/while, whose 'do' is counted)."""
        depth, t = 1, self.t
        while depth:
            k, v = t[self.i]
            if k == "eof": raise SyntaxError("unterminated block")
            if k == "name":
                if v in ("function", "if", "do", "repeat"): depth += 1
                elif v in ("end", "until"): depth -= 1
            self.i += 1

    def funcbody(self):
        self.expect("op", "(")
        while not self.accept("op", ")"): self.i += 1
        f = Func(self.i, self.scope)
        self.skip_block()
        return f

    def chunk(self, stop_at_end=False):
        """Run statements. Returns the value of a top-level `return`, else None."""
        t = self.t
        while True:
            k, v = t[self.i]
            if k == "eof": return None
            if k == "op" and v == ";": self.i += 1; continue
            if k == "name":
                if v == "end" and stop_at_end: return None
                if v == "return":
                    self.i += 1
                    k2, v2 = t[self.i]
                    if k2 == "eof" or (k2 == "name" and v2 == "end"): return None
                    return self.expr()
                if v == "local":
                    self.i += 1
                    if self.accept("name", "function"):
                        name = t[self.i][1]; self.i += 1
                        self.scope[name] = self.funcbody(); continue
                    names = [t[self.i][1]]; self.i += 1
                    while self.accept("op", ","): names.append(t[self.i][1]); self.i += 1
                    vals = []
                    if self.accept("op", "="):
                        if t[self.i] == ("op", "..."): self.i += 1; vals = list(self.varargs)
                        else:
                            vals = [self.expr()]
                            while self.accept("op", ","): vals.append(self.expr())
                    for j, nm in enumerate(names): self.scope[nm] = vals[j] if j < len(vals) else None
                    continue
                if v == "function":
                    self.i += 1
                    path = [t[self.i][1]]; self.i += 1
                    while t[self.i][0] == "op" and t[self.i][1] in (".", ":"):
                        path.append(t[self.i + 1][1]); self.i += 2
                    f = self.funcbody()
                    self.scope.setdefault("__functions__", {})[".".join(path)] = f
                    continue
                if v in ("if", "for", "while", "do", "repeat"):
                    self.i += 1
                    if v in ("for", "while"):
                        while not (t[self.i] == ("name", "do")): self.i += 1
                        self.i += 1
                    self.skip_block(); continue
            # assignment or call statement
            val, cont, key = self.suffixed()
            if self.accept("op", "="):
                rhs = self.expr()
                if isinstance(cont, dict) and key is not None and not isinstance(key, Undef):
                    if rhs is None: cont.pop(key, None)
                    else: cont[key] = rhs
            # a bare call: nothing to do

def index(val, key, reader):
    if isinstance(val, dict):
        if isinstance(key, float) and key.is_integer(): key = int(key)
        if key in val: return val[key]
        return None
    if isinstance(val, Undef): return Undef(val.name + "." + str(key))
    if val is None:
        reader.undef.add("index nil with " + str(key))
        return Undef("nil." + str(key))
    return None

def lua_str(v):
    if isinstance(v, float) and v.is_integer(): return str(int(v))
    return str(v)
def seqlen(d):
    n = 0
    while (n + 1) in d: n += 1
    return n
def seq(d):
    out, n = [], 1
    while d is not None and n in d: out.append(d[n]); n += 1
    return out
def totable(lst): return {i + 1: v for i, v in enumerate(lst)}

