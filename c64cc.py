#!/usr/bin/env python3
"""
c64cc - GCC-style translator: C / C++ / JavaScript / Python subset -> Commodore 64 BASIC V2.
Pure standard library. Python 3.8+. Runs on Windows, macOS and Linux.
"""
import os
import re
import sys

VERSION = "c64cc 1.0 (Commodore 64 BASIC V2 back end)"


class CompileError(Exception):
    def __init__(self, msg, line=None):
        super().__init__(msg)
        self.line = line


# ---------------------------------------------------------------- lexer
ESC = {'n': '\n', 't': '\t', 'r': '\r', '0': '\0', '\\': '\\', "'": "'", '"': '"'}
OPS = ('===', '!==', '<<=', '>>=',
       '==', '!=', '<=', '>=', '&&', '||', '++', '--',
       '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '<<', '>>', '::', '//')
OPS1 = set('+-*/%<>=!&|^~?:;,.(){}[]')
NUM_RE = re.compile(r'0[xX][0-9a-fA-F]+|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?')
ID_RE = re.compile(r'[A-Za-z_]\w*')
CHR_RE = re.compile(r"'(\\.|[^'\\])'")


def lex(line, lang, lineno=0):
    """Tokenise one line. lang is 'c', 'cpp', 'js' or 'py'."""
    toks, i, n = [], 0, len(line)
    while i < n:
        c = line[i]
        if c in ' \t\r':
            i += 1
        elif lang == 'py' and c == '#':
            break
        elif lang != 'py' and line.startswith('//', i):
            break
        elif c.isdigit() or (c == '.' and i + 1 < n and line[i + 1].isdigit()):
            m = NUM_RE.match(line, i)
            s = m.group(0)
            i = m.end()
            while i < n and line[i] in 'uUlLfF':
                i += 1
            if s[:2] in ('0x', '0X'):
                v = int(s, 16)
            elif '.' in s or 'e' in s or 'E' in s:
                v = float(s)
            else:
                v = int(s)
            toks.append(('num', v, lineno))
        elif c.isalpha() or c == '_':
            m = ID_RE.match(line, i)
            toks.append(('id', m.group(0), lineno))
            i = m.end()
        elif c == '"' or (c == "'" and lang not in ('c', 'cpp')):
            j, buf = i + 1, []
            while j < n and line[j] != c:
                if line[j] == '\\' and j + 1 < n:
                    buf.append(ESC.get(line[j + 1], line[j + 1]))
                    j += 2
                else:
                    buf.append(line[j])
                    j += 1
            if j >= n:
                raise CompileError('unterminated string literal', lineno)
            toks.append(('str', ''.join(buf), lineno))
            i = j + 1
        elif c == "'":
            m = CHR_RE.match(line, i)
            if not m:
                raise CompileError('malformed character literal', lineno)
            ch = m.group(1)
            if ch[0] == '\\':
                ch = ESC.get(ch[1], ch[1])
            toks.append(('num', ord(ch), lineno))
            i = m.end()
        else:
            op = next((o for o in OPS if line.startswith(o, i)), None)
            if op is None:
                if c not in OPS1:
                    raise CompileError(f'unexpected character {c!r}', lineno)
                op = c
            toks.append(('op', op, lineno))
            i += len(op)
    return toks


def strip_c_comments(src):
    """Remove /* */ and // comments, keeping newlines so line numbers survive."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in '"\'':
            j = i + 1
            while j < n and src[j] not in (c, '\n'):
                j += 2 if src[j] == '\\' else 1
            j = min(j + 1, n) if (j < n and src[j] == c) else min(j, n)
            out.append(src[i:j])
            i = j
        elif src.startswith('//', i):
            j = src.find('\n', i)
            i = n if j < 0 else j
        elif src.startswith('/*', i):
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            out.append('\n' * src.count('\n', i, j))
            i = j
        else:
            out.append(c)
            i += 1
    return ''.join(out)


# ---------------------------------------------------------------- C preprocessor
C64_DEFINES = {
    'C64_BORDER': '53280', 'C64_BACKGROUND': '53281', 'C64_TEXTCOLOR': '646',
    'C64_SCREEN': '1024', 'C64_COLORRAM': '55296', 'C64_SID': '54272',
    'C64_KEYCOUNT': '198',
    'COLOR_BLACK': '0', 'COLOR_WHITE': '1', 'COLOR_RED': '2', 'COLOR_CYAN': '3',
    'COLOR_PURPLE': '4', 'COLOR_GREEN': '5', 'COLOR_BLUE': '6', 'COLOR_YELLOW': '7',
    'COLOR_ORANGE': '8', 'COLOR_BROWN': '9', 'COLOR_LIGHTRED': '10',
    'COLOR_DARKGRAY': '11', 'COLOR_GRAY': '12', 'COLOR_LIGHTGREEN': '13',
    'COLOR_LIGHTBLUE': '14', 'COLOR_LIGHTGRAY': '15',
    'SID_TRIANGLE': '16', 'SID_SAWTOOTH': '32', 'SID_PULSE': '64', 'SID_NOISE': '128',
    'SID_GATE': '1',
    'TRUE': '1', 'FALSE': '0', 'NULL': '0',
}


def expand(toks, macros, depth=0):
    """Expand object-like macros in a token list."""
    out = []
    for t in toks:
        if t[0] == 'id' and t[1] in macros and depth < 16:
            out.extend(expand(lex(macros[t[1]], 'c', t[2]), macros, depth + 1))
        else:
            out.append(t)
    return out


def find_include(name, here, opts):
    for d in [os.path.dirname(os.path.abspath(here))] + list(opts.includes):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def preprocess(src, fname, macros, opts, out, stack):
    """Appends the token stream of src to out. Supports #define/#undef,
    #ifdef/#ifndef/#else/#endif, #include "file" and #include <c64.h>."""
    src = strip_c_comments(src)
    cond = []

    def active():
        return not cond or (cond[-1][0] and cond[-1][1])

    for lineno, line in enumerate(src.split('\n'), 1):
        s = line.strip()
        if s.startswith('#'):
            m = re.match(r'#\s*(\w*)\s*(.*)$', s)
            d, rest = m.group(1), m.group(2).strip()
            if d in ('ifdef', 'ifndef'):
                name = rest.split()[0] if rest else ''
                cond.append((active(), (name in macros) == (d == 'ifdef')))
            elif d == 'else' and cond:
                p, v = cond[-1]
                cond[-1] = (p, not v)
            elif d == 'endif' and cond:
                cond.pop()
            elif not active():
                continue
            elif d == 'define':
                mm = re.match(r'(\w+)\s*(.*)$', rest)
                if not mm:
                    raise CompileError('malformed #define', lineno)
                macros[mm.group(1)] = mm.group(2).strip()
            elif d == 'undef':
                macros.pop(rest.split()[0] if rest else '', None)
            elif d == 'include':
                if rest in ('<c64.h>', '"c64.h"'):
                    macros.update(C64_DEFINES)
                elif rest.startswith('"'):
                    path = find_include(rest[1:rest.rfind('"')], fname, opts)
                    if path is None:
                        raise CompileError(f'{rest}: No such file or directory', lineno)
                    if path in stack:
                        raise CompileError('recursive #include', lineno)
                    with open(path, encoding='utf-8', errors='replace') as fh:
                        preprocess(fh.read(), path, macros, opts, out, stack + [path])
                # <stdio.h>, <stdlib.h>, <iostream> etc. are accepted and ignored
            elif d == 'error':
                raise CompileError('#error ' + rest, lineno)
            elif d:
                raise CompileError(f'unsupported directive #{d}', lineno)
            continue
        if active():
            out.extend(expand(lex(line, opts.lang, lineno), macros))


def front_c(src, fname, opts):
    toks = []
    preprocess(src, fname, dict(opts.defines), opts, toks, [fname])
    return toks


# ---------------------------------------------------------------- C++ rewrites
def cout_statement(toks, j, ln):
    """cout << a << b << endl;  ->  print(a, b);   (write(...) when there is no endl)."""
    parts, depth = [[]], 0
    while j < len(toks) and not (toks[j][0] == 'op' and toks[j][1] == ';' and depth == 0):
        t = toks[j]
        if t[0] == 'op' and t[1] == '<<' and depth == 0:
            parts.append([])
        else:
            if t[0] == 'op' and t[1] in ('(', '['):
                depth += 1
            elif t[0] == 'op' and t[1] in (')', ']'):
                depth -= 1
            parts[-1].append(t)
        j += 1
    newline = any(len(p) == 1 and p[0][1] == 'endl' for p in parts)
    items = [p for p in parts if p and not (len(p) == 1 and p[0][1] == 'endl')]
    out = [('id', 'print' if newline else 'write', ln), ('op', '(', ln)]
    for idx, p in enumerate(items):
        if idx:
            out.append(('op', ',', ln))
        out.extend(p)
    out += [('op', ')', ln), ('op', ';', ln)]
    return j + 1, out


def cpp_rewrite(toks):
    mapped, i = [], 0
    while i < len(toks):
        k, v, ln = toks[i]
        if k == 'id' and v == 'using':
            while i < len(toks) and toks[i][1] != ';':
                i += 1
            i += 1
            continue
        if k == 'id' and v == 'std' and i + 1 < len(toks) and toks[i + 1][1] == '::':
            i += 2
            continue
        if k == 'id' and v in ('bool', 'auto'):
            mapped.append(('id', 'int', ln))
        elif k == 'id' and v in ('true', 'false'):
            mapped.append(('num', 1 if v == 'true' else 0, ln))
        elif k == 'id' and v == 'nullptr':
            mapped.append(('num', 0, ln))
        else:
            mapped.append(toks[i])
        i += 1
    out, i = [], 0
    while i < len(mapped):
        if mapped[i][0] == 'id' and mapped[i][1] == 'cout':
            i, seg = cout_statement(mapped, i + 1, mapped[i][2])
            out.extend(seg)
        else:
            out.append(mapped[i])
            i += 1
    return out


def front_cpp(src, fname, opts):
    return cpp_rewrite(front_c(src, fname, opts))


# ---------------------------------------------------------------- JavaScript
JS_TYPE_WORDS = {'let': 'int', 'const': 'int', 'var': 'int', 'function': 'int'}


def front_js(src):
    """JavaScript subset: let/const/var/function, console.log, ===, !==, true/false/null."""
    src = strip_c_comments(src)
    toks = []
    for ln, line in enumerate(src.split('\n'), 1):
        toks.extend(lex(line, 'js', ln))
    out, i = [], 0
    while i < len(toks):
        k, v, ln = toks[i]
        if k == 'id' and v == 'console' and i + 2 < len(toks) \
                and toks[i + 1][1] == '.' and toks[i + 2][1] == 'log':
            out.append(('id', 'print', ln))
            i += 3
            continue
        if k == 'id' and v in JS_TYPE_WORDS:
            out.append(('id', JS_TYPE_WORDS[v], ln))
        elif k == 'id' and v in ('true', 'false'):
            out.append(('num', 1 if v == 'true' else 0, ln))
        elif k == 'id' and v in ('null', 'undefined'):
            out.append(('num', 0, ln))
        elif k == 'op' and v in ('===', '!=='):
            out.append(('op', v[:2], ln))
        else:
            out.append(toks[i])
        i += 1
    return out


# ---------------------------------------------------------------- Python
PY_NAMES = {'and': '&&', 'or': '||', 'not': '!'}
PY_CONSTS = {'True': 1, 'False': 0, 'None': 0}


def split_top(toks):
    parts, depth = [[]], 0
    for t in toks:
        if t[0] == 'op' and t[1] in ('(', '['):
            depth += 1
        elif t[0] == 'op' and t[1] in (')', ']'):
            depth -= 1
        if t[0] == 'op' and t[1] == ',' and depth == 0:
            parts.append([])
        else:
            parts[-1].append(t)
    return parts


def py_for(out, ln):
    """for NAME in range(a[, b]):  ->  for (NAME = a; NAME < b; NAME++) {"""
    if (len(out) < 6 or out[1][0] != 'id' or out[2][1] != 'in' or out[3][1] != 'range'
            or out[4][1] != '(' or out[-1][1] != ')'):
        raise CompileError("only 'for NAME in range(...):' loops are supported", ln)
    var = out[1]
    args = split_top(out[5:-1])
    if len(args) == 1:
        start, end = [('num', 0, ln)], args[0]
    elif len(args) == 2:
        start, end = args
    else:
        raise CompileError('range() with a step is not supported', ln)

    def op(s):
        return ('op', s, ln)

    def par(ts):
        return [op('(')] + ts + [op(')')]

    return ([('id', 'for', ln), op('('), var, op('=')] + par(start) + [op(';')]
            + [var, op('<')] + par(end) + [op(';'), var, op('++'), op(')')])


def py_line(lt, ln):
    out = []
    for k, v, l in lt:
        if k == 'id' and v in PY_NAMES:
            out.append(('op', PY_NAMES[v], l))
        elif k == 'id' and v in PY_CONSTS:
            out.append(('num', PY_CONSTS[v], l))
        else:
            out.append((k, v, l))
    if not out:
        return out
    head = out[0][1] if out[0][0] == 'id' else None
    if head == 'pass':
        return []
    if head == 'elif':
        return [('id', 'else', ln), ('id', 'if', ln)] + out[1:]
    if head == 'def':
        return [('id', 'int', ln)] + out[1:]
    if head == 'for':
        return py_for(out, ln)
    return out


def front_py(src):
    """Python subset: indentation becomes { } and line ends become ';'."""
    toks, stack, last = [], [], 1
    for ln, raw in enumerate(src.replace('\r', '').split('\n'), 1):
        raw = raw.expandtabs(4)
        body = raw.lstrip(' ')
        last = ln
        lt = lex(body, 'py', ln) if body.strip() else []
        if not lt:
            continue
        indent = len(raw) - len(body)
        while stack and stack[-1] >= indent:
            stack.pop()
            toks.append(('op', '}', ln))
        header = lt[-1][0] == 'op' and lt[-1][1] == ':'
        if header:
            lt = lt[:-1]
        if not lt:
            raise CompileError("expected a statement before ':'", ln)
        toks.extend(py_line(lt, ln))
        if header:
            toks.append(('op', '{', ln))
            stack.append(indent)
        else:
            toks.append(('op', ';', ln))
    while stack:
        stack.pop()
        toks.append(('op', '}', last))
    return toks


# ---------------------------------------------------------------- dispatch
def read_tokens(src, lang, fname, opts):
    opts.lang = lang
    if lang == 'c':
        return front_c(src, fname, opts)
    if lang == 'cpp':
        return front_cpp(src, fname, opts)
    if lang == 'js':
        return front_js(src)
    if lang == 'py':
        return front_py(src)
    raise CompileError(f"unsupported language '{lang}'")


# ---------------------------------------------------------------- parser
KEYWORDS = {'if', 'else', 'while', 'do', 'for', 'return', 'break', 'continue',
            'switch', 'case', 'default', 'goto', 'struct', 'class', 'sizeof',
            'typedef', 'enum'}
TYPEWORDS = {'int', 'char', 'short', 'long', 'unsigned', 'signed', 'bool', 'void',
             'float', 'double', 'const', 'static', 'volatile', 'auto'}
ASSIGN_OPS = {'=', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '<<=', '>>='}
PREC = {'||': 1, '&&': 2, '|': 3, '^': 4, '&': 5, '==': 6, '!=': 6,
        '<': 7, '>': 7, '<=': 7, '>=': 7, '<<': 8, '>>': 8,
        '+': 9, '-': 9, '*': 10, '/': 10, '//': 10, '%': 10}


class Parser:
    def __init__(self, toks):
        self.t = toks + [('eof', None, toks[-1][2] if toks else 0)]
        self.i = 0

    def tk(self, k=0):
        return self.t[min(self.i + k, len(self.t) - 1)]

    def is_(self, v, k=0):
        t = self.tk(k)
        return t[0] in ('op', 'id') and t[1] == v

    def eat(self, v):
        if self.is_(v):
            self.i += 1
            return True
        return False

    def need(self, v):
        if not self.eat(v):
            self.error(f"expected '{v}' before {self.desc()}")

    def desc(self):
        t = self.tk()
        return 'end of input' if t[0] == 'eof' else repr(t[1])

    def error(self, msg):
        raise CompileError(msg, self.tk()[2])

    def ident(self):
        t = self.tk()
        if t[0] != 'id' or t[1] in KEYWORDS or t[1] in TYPEWORDS:
            self.error(f"expected identifier before {self.desc()}")
        self.i += 1
        return t[1]

    def is_type(self):
        t = self.tk()
        return t[0] == 'id' and t[1] in TYPEWORDS

    def parse_type(self):
        kinds = set()
        while self.is_type():
            kinds.add(self.tk()[1])
            self.i += 1
        if 'void' in kinds:
            return 'void'
        if kinds & {'float', 'double'}:
            return 'float'
        return 'int'

    def program(self):
        funcs, decls, stmts = [], [], []
        while self.tk()[0] != 'eof':
            if self.eat(';'):
                continue
            if self.is_type():
                typ = self.parse_type()
                name = self.ident()
                if self.is_('('):
                    f = self.function(typ, name)
                    if f is not None:
                        funcs.append(f)
                else:
                    stmts.append(('decl', self.declarators(typ, name)))
            else:
                stmts.append(self.statement())
        return funcs, decls, stmts

    def function(self, rtyp, name):
        self.need('(')
        params = []
        if self.is_('void') and self.is_(')', 1):
            self.i += 1
        while not self.is_(')'):
            ptyp = self.parse_type() if self.is_type() else 'int'
            params.append((self.ident(), ptyp))
            if not self.eat(','):
                break
        self.need(')')
        if self.eat(';'):
            return None
        return ('func', rtyp, name, params, self.block())

    def declarators(self, typ, name, semi=True):
        items = []
        while True:
            has_dims, dims, init = False, None, None
            if self.eat('['):
                has_dims = True
                if not self.is_(']'):
                    dims = self.assign()
                self.need(']')
            if self.eat('='):
                init = self.init_list() if self.is_('{') else self.assign()
            items.append((name, has_dims, dims, init, typ))
            if not self.eat(','):
                break
            name = self.ident()
        if semi:
            self.need(';')
        return items

    def init_list(self):
        self.need('{')
        vals = []
        while not self.is_('}'):
            vals.append(self.assign())
            if not self.eat(','):
                break
        self.need('}')
        return ('initlist', vals)

    def block(self):
        self.need('{')
        stmts = []
        while not self.is_('}'):
            if self.tk()[0] == 'eof':
                self.error("expected '}' before end of input")
            stmts.append(self.statement())
        self.i += 1
        return ('block', stmts)

    def statement(self):
        t = self.tk()
        if self.eat(';'):
            return ('empty',)
        if self.is_('{'):
            return self.block()
        if t[0] == 'id':
            w = t[1]
            if w == 'if':
                self.i += 1
                c = self.expr()
                th = self.statement()
                el = self.statement() if self.eat('else') else None
                return ('if', c, th, el)
            if w == 'while':
                self.i += 1
                c = self.expr()
                return ('while', c, self.statement())
            if w == 'do':
                self.i += 1
                body = self.statement()
                self.need('while')
                c = self.expr()
                self.need(';')
                return ('dowhile', body, c)
            if w == 'for':
                return self.for_stmt()
            if w == 'return':
                self.i += 1
                e = None if self.is_(';') else self.expr()
                self.need(';')
                return ('return', e)
            if w in ('break', 'continue'):
                self.i += 1
                self.need(';')
                return (w,)
            if w in ('switch', 'case', 'default', 'goto'):
                self.error(f"'{w}' is not supported by c64cc; use if/else chains")
            if w in TYPEWORDS:
                typ = self.parse_type()
                name = self.ident()
                return ('decl', self.declarators(typ, name))
        e = self.expr()
        self.need(';')
        return ('expr', e)

    def for_stmt(self):
        self.i += 1
        self.need('(')
        init = None
        if self.is_type():
            typ = self.parse_type()
            name = self.ident()
            init = ('decl', self.declarators(typ, name, semi=False))
            self.need(';')
        elif not self.is_(';'):
            init = ('expr', self.expr())
            self.need(';')
        else:
            self.i += 1
        cond = None if self.is_(';') else self.expr()
        self.need(';')
        step = None if self.is_(')') else self.expr()
        self.need(')')
        return ('for', init, cond, step, self.statement())

    def expr(self):
        e = self.assign()
        while self.eat(','):
            e = ('seq', e, self.assign())
        return e

    def assign(self):
        lhs = self.ternary()
        t = self.tk()
        if t[0] == 'op' and t[1] in ASSIGN_OPS:
            self.i += 1
            return ('assign', t[1], lhs, self.assign())
        return lhs

    def ternary(self):
        c = self.binary(1)
        if self.eat('?'):
            a = self.assign()
            self.need(':')
            b = self.ternary()
            return ('cond', c, a, b)
        return c

    def binary(self, minp):
        lhs = self.unary()
        while True:
            t = self.tk()
            p = PREC.get(t[1]) if t[0] == 'op' else None
            if p is None or p < minp:
                return lhs
            self.i += 1
            lhs = ('bin', t[1], lhs, self.binary(p + 1))

    def unary(self):
        t = self.tk()
        if t[0] == 'op':
            if t[1] in ('-', '+', '!', '~'):
                self.i += 1
                a = self.unary()
                return a if t[1] == '+' else ('un', t[1], a)
            if t[1] in ('++', '--'):
                self.i += 1
                return ('incdec', t[1], True, self.unary())
            if t[1] == '(' and self.tk(1)[0] == 'id' and self.tk(1)[1] in TYPEWORDS:
                self.i += 1
                typ = self.parse_type()
                self.need(')')
                return ('cast', typ, self.unary())
        return self.postfix()

    def postfix(self):
        e = self.primary()
        while True:
            if self.eat('['):
                idx = self.expr()
                self.need(']')
                if e[0] != 'var':
                    self.error('subscripted value is not an array')
                e = ('index', e[1], idx)
            elif self.is_('++') or self.is_('--'):
                op = self.tk()[1]
                self.i += 1
                e = ('incdec', op, False, e)
            else:
                return e

    def primary(self):
        t = self.tk()
        if t[0] == 'num':
            self.i += 1
            return ('num', t[1])
        if t[0] == 'str':
            self.i += 1
            return ('str', t[1])
        if t[0] == 'id':
            if t[1] in KEYWORDS:
                self.error(f"unexpected keyword '{t[1]}'")
            self.i += 1
            if self.eat('('):
                args = []
                while not self.is_(')'):
                    args.append(self.assign())
                    if not self.eat(','):
                        break
                self.need(')')
                return ('call', t[1], args)
            return ('var', t[1])
        if self.eat('('):
            e = self.expr()
            self.need(')')
            return e
        self.error(f"expected expression before {self.desc()}")


def parse(toks):
    """Returns (functions, global_declarations, top_level_statements)."""
    return Parser(toks).program()


# ============================================================ code generator
PREC_OR, PREC_AND, PREC_REL, PREC_ADD, PREC_MUL, PREC_UN, PREC_POW, PREC_ATOM = 1, 2, 3, 4, 5, 6, 7, 9
INT_MIN, INT_MAX = -32768, 32767
INT16 = False      # -mint16: C int uses BASIC 16-bit % variables (fast, but ?ILLEGAL QUANTITY on overflow)
SIMPLE_RE = re.compile(r'-?[A-Z][A-Z0-9]*%?')
REF_RE = re.compile(r'\{L:([^}]+)\}')
RESERVED = {'IF', 'ON', 'OR', 'TO', 'FN', 'GO', 'ST', 'TI', 'AT'}


def J(name):
    """Placeholder for a line label, resolved by the layout step."""
    return '{L:' + name + '}'


def name_pool():
    """Two-letter BASIC names. Names starting with Z are reserved for the runtime (ZR%, ZF, ZK$)."""
    for a in 'ABCDEFGHIJKLMNOPQRSTUVWXY':
        for b in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789':
            if a + b not in RESERVED:
                yield a + b


class Ex:
    """A compiled expression: BASIC text, binding strength, C type, constant value."""
    __slots__ = ('text', 'prec', 'typ', 'isbool', 'const')

    def __init__(self, text, prec=PREC_ATOM, typ='int', isbool=False, const=None):
        self.text, self.prec, self.typ = text, prec, typ
        self.isbool, self.const = isbool, const


class Sym:
    """A C variable or temporary mapped onto a two-letter BASIC name.
    fl=True means float storage even though the C type is int (used for FOR loop counters)."""
    __slots__ = ('base', 'typ', 'arr', 'fl')

    def __init__(self, base, typ, arr=False, fl=False):
        self.base, self.typ, self.arr, self.fl = base, typ, arr, fl

    def ref(self):
        return self.base + ('%' if self.typ == 'int' and not self.fl and INT16 else '')


class Func:
    def __init__(self, name, ret, params, scope, body):
        self.name, self.ret = name, ret
        self.params, self.scope, self.body = params, scope, body
        self.retvar = None if ret == 'void' else ('ZR%' if ret == 'int' and INT16 else 'ZF')


ZERO = Ex('0', PREC_ATOM, 'int', False, 0)


def iter_nodes(node):
    """Yield every tuple inside an AST fragment, depth first."""
    if isinstance(node, tuple):
        yield node
        for c in node:
            yield from iter_nodes(c)
    elif isinstance(node, list):
        for c in node:
            yield from iter_nodes(c)


def tags_in(node, kinds):
    return any(n[0] in kinds for n in iter_nodes(node) if n and isinstance(n[0], str))


def modifies(node, name):
    """True if node assigns to the plain variable `name`."""
    for n in iter_nodes(node):
        if len(n) == 4 and n[0] == 'assign' and n[2] == ('var', name):
            return True
        if len(n) == 4 and n[0] == 'incdec' and n[3] == ('var', name):
            return True
    return False


def vars_in(node):
    return {n[1] for n in iter_nodes(node) if len(n) == 2 and n[0] == 'var'}


def ast_pure(e):
    """No calls, assignments or array reads: safe to evaluate more than once."""
    if e[0] in ('num', 'var'):
        return True
    if e[0] == 'un':
        return ast_pure(e[2])
    if e[0] == 'bin' and e[1] not in ('&&', '||'):
        return ast_pure(e[2]) and ast_pure(e[3])
    return False


def ast_const(e):
    if e is None:
        return None
    if e[0] == 'num':
        return e[1]
    if e[0] == 'un' and e[1] == '-':
        c = ast_const(e[2])
        return None if c is None else -c
    if e[0] == 'bin' and e[1] in ('+', '-', '*'):
        a, b = ast_const(e[2]), ast_const(e[3])
        if a is None or b is None:
            return None
        return a + b if e[1] == '+' else a - b if e[1] == '-' else a * b
    return None


def fmt_float(v):
    s = repr(float(v)).upper()
    return s[:-2] if s.endswith('.0') else s


def mknum(v, typ):
    text = fmt_float(v) if typ == 'float' else str(int(v))
    return Ex(text, PREC_ATOM if v >= 0 else PREC_UN, typ, False, v)


def fold(op, a, b, typ):
    """Compile-time evaluation of a binary operator. Returns None when not possible."""
    try:
        if op == '+':
            return a + b
        if op == '-':
            return a - b
        if op == '*':
            return a * b
        if op == '/':
            if typ == 'float':
                return a / b
            q = abs(int(a)) // abs(int(b))
            return q if (a < 0) == (b < 0) else -q
        if op == '%':
            q = abs(int(a)) // abs(int(b))
            q = q if (a < 0) == (b < 0) else -q
            return int(a) - int(b) * q
        if op == '&':
            return int(a) & int(b)
        if op == '|':
            return int(a) | int(b)
        if op == '^':
            return int(a) ^ int(b)
        if op == '<<':
            return int(a) * 2 ** int(b)
        if op == '>>':
            return int(a) >> int(b)
    except (ZeroDivisionError, ValueError, OverflowError):
        return None
    return None


def paren(x, p, right=False):
    """x's text, wrapped in parentheses if BASIC would bind it too loosely here."""
    if right:
        wrap = x.prec <= p or x.text.startswith('-')
    else:
        wrap = x.prec < p
    return f"({x.text})" if wrap else x.text


def inlineable(items):
    """Can these statements be joined after THEN on one BASIC line?"""
    if not items:
        return False
    for kind, text in items:
        if kind != 's' or text.split(' ', 1)[0] in ('IF', 'FOR', 'NEXT'):
            return False
    return True


def basic_str(s):
    """C string -> BASIC string expression (quotes and newlines need CHR$ calls)."""
    pieces, buf = [], []

    def flush():
        pieces.append('"' + ''.join(buf) + '"')
        buf.clear()

    for ch in s:
        if ch == '"':
            flush()
            pieces.append('CHR$(34)')
        elif ch == '\n':
            flush()
            pieces.append('CHR$(13)')
        elif ch.isascii():
            buf.append(ch)
        else:
            buf.append('?')
    flush()
    pieces = [p for p in pieces if p != '""'] or ['""']
    return '+'.join(pieces)


class CodeGen:
    """Turns the AST into a list of items: ('s', basic_text) or ('l', label_name)."""

    def __init__(self, opts):
        self.opts = opts
        self.names = name_pool()
        self.dynamic = opts.lang in ('py', 'js')     # every value is a float; names are global
        self.globals = {}
        self.scopes = [self.globals]
        self.out = []
        self.dims = []
        self.funcs = {}
        self.loops = []                              # (break_label, continue_label)
        self.nlabel = 0
        self.cur_ret, self.cur_retvar = None, None   # None while compiling top-level code

    # ---- plumbing
    def warn(self, msg):
        if self.opts.werror:
            raise CompileError(msg)
        if not self.opts.nowarn:
            print(f"{self.opts.fname}: warning: {msg}", file=sys.stderr)

    def take(self):
        try:
            return next(self.names)
        except StopIteration:
            raise CompileError("program needs more than 900 variables and temporaries; "
                               "split it into smaller programs")

    def temp(self, typ):
        return Sym(self.take(), 'float' if self.dynamic else typ)

    def label(self):
        self.nlabel += 1
        return f"L{self.nlabel}"

    def emit(self, text):
        self.out.append(('s', text))

    def place(self, name):
        self.out.append(('l', name))

    def lookup(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def need(self, name):
        sym = self.lookup(name)
        if sym is None:
            raise CompileError(f"'{name}' was not declared in this scope")
        return sym

    def declare(self, name, typ, arr=False):
        sym = Sym(self.take(), typ, arr)
        self.scopes[-1][name] = sym
        return sym

    def capture(self, fn):
        """Run fn with a fresh output list and return what it emitted."""
        saved, self.out = self.out, []
        fn()
        items, self.out = self.out, saved
        return items

    # ---- expressions
    def gen(self, e):
        """Compile expression e. Statements it needs are emitted first. Returns an Ex."""
        tag = e[0]
        if tag == 'num':
            return mknum(e[1], 'float' if isinstance(e[1], float) else 'int')
        if tag == 'var':
            sym = self.need(e[1])
            if sym.arr:
                raise CompileError(f"array '{e[1]}' used without an index")
            return Ex(sym.ref(), PREC_ATOM, sym.typ)
        if tag == 'index':
            sym = self.need(e[1])
            if not sym.arr:
                raise CompileError(f"'{e[1]}' is not an array")
            idx = self.valx(self.gen(e[2]))
            return Ex(f"{sym.ref()}({idx.text})", PREC_ATOM, sym.typ)
        if tag == 'str':
            raise CompileError("string values only work as arguments of print(), write() and c64_*() file calls")
        if tag == 'call':
            return self.call(e[1], e[2])
        if tag == 'un':
            return self.unary(e[1], self.gen(e[2]))
        if tag == 'bin':
            if e[1] in ('&&', '||'):
                return self.logical(e[1], e[2], e[3])
            return self.binary(e[1], self.gen(e[2]), self.gen(e[3]))
        if tag == 'cond':
            return self.ternary(e[1], e[2], e[3])
        if tag == 'cast':
            x = self.valx(self.gen(e[2]))
            if e[1] == 'int':
                return self.to_int(x)
            return Ex(x.text, x.prec, 'float', False, x.const)
        if tag == 'incdec':
            return self.incdec(e[1], e[2], e[3])
        if tag == 'assign':
            return self.assign(e[1], e[2], e[3])
        if tag == 'seq':
            self.stmt_expr(e[1])
            return self.gen(e[2])
        raise CompileError(f"internal error: unknown expression '{tag}'")

    def valx(self, x):
        """C value form: BASIC comparisons give -1/0, C wants 1/0."""
        if x.isbool:
            return Ex(f"-({x.text})", PREC_UN, 'int')
        return x

    def to_int(self, x):
        """C-style truncation toward zero (BASIC INT() floors instead)."""
        if x.typ != 'float':
            return x
        if x.const is not None:
            return mknum(int(x.const), 'int')
        s = self.simple(x)
        return Ex(f"SGN({s.text})*INT(ABS({s.text}))", PREC_MUL, 'int')

    def coerce(self, typ, ev):
        """Convert a value for storage in a C variable of type typ (C truncates float -> int)."""
        if typ == 'int' and ev.typ == 'float':
            return self.to_int(ev)
        return ev

    def truth(self, x):
        """Form usable with AND/OR: always -1 (true) or 0 (false)."""
        if x.isbool:
            return x
        return Ex(f"{paren(x, PREC_ADD)}<>0", PREC_REL, 'int', True)

    def simple(self, x):
        """Make x safe to repeat: constants and plain variables stay, anything else goes to a temporary."""
        if x.const is not None or SIMPLE_RE.fullmatch(x.text):
            return x
        t = self.temp(x.typ)
        self.emit(f"{t.ref()}={x.text}")
        return Ex(t.ref(), PREC_ATOM, x.typ)

    def unary(self, op, x):
        if op == '!':
            if x.const is not None:
                return mknum(int(not x.const), 'int')
            base = x if x.isbool else self.valx(x)
            return Ex(f"{paren(base, PREC_ADD)}=0", PREC_REL, 'int', True)
        v = self.valx(x)
        if op == '-':
            if v.const is not None:
                return mknum(-v.const, v.typ)
            return Ex(f"-{paren(v, PREC_POW, True)}", PREC_UN, v.typ)
        if op == '~':                               # ~x == -x-1
            if v.const is not None:
                return mknum(~int(v.const), 'int')
            return Ex(f"-{paren(v, PREC_POW, True)}-1", PREC_ADD, 'int')
        raise CompileError(f"operator '{op}' is not supported")

    def binary(self, op, a, b):
        va, vb = self.valx(a), self.valx(b)
        if op in ('==', '!=', '<', '>', '<=', '>='):
            cop = {'==': '=', '!=': '<>'}.get(op, op)
            return Ex(f"{paren(va, PREC_ADD)}{cop}{paren(vb, PREC_ADD, True)}", PREC_REL, 'int', True)
        typ = 'float' if (self.dynamic or 'float' in (va.typ, vb.typ)) else 'int'
        if va.const is not None and vb.const is not None:
            fop, ftyp = ('/', 'int') if op == '//' else (op, typ)
            r = fold(fop, va.const, vb.const, ftyp)
            if r is not None:
                return mknum(r, ftyp)
        if op in ('+', '-'):
            return Ex(f"{paren(va, PREC_ADD)}{op}{paren(vb, PREC_ADD, True)}", PREC_ADD, typ)
        if op == '*':
            return Ex(f"{paren(va, PREC_MUL)}*{paren(vb, PREC_MUL, True)}", PREC_MUL, typ)
        if op == '/' and typ == 'float':
            return Ex(f"{paren(va, PREC_MUL)}/{paren(vb, PREC_MUL, True)}", PREC_MUL, 'float')
        if op in ('/', '//'):
            return self.trunc_div(va, vb)
        if op == '%':
            return self.trunc_mod(va, vb)
        if op in ('&', '|'):
            p = PREC_AND if op == '&' else PREC_OR
            word = 'AND' if op == '&' else 'OR'
            return Ex(f"{paren(va, p)} {word} {paren(vb, p, True)}", p, 'int')
        if op == '^':                               # a^b == (a OR b)-(a AND b)
            a2, b2 = self.simple(va), self.simple(vb)
            return Ex(f"({a2.text} OR {b2.text})-({a2.text} AND {b2.text})", PREC_ADD, 'int')
        if op in ('<<', '>>'):
            if vb.const is not None and 0 <= vb.const < 15:
                k = str(2 ** int(vb.const))
            else:
                k = f"2^({vb.text})"
            if op == '<<':
                return Ex(f"{paren(va, PREC_MUL)}*{k}", PREC_MUL, 'int')
            return Ex(f"INT({paren(va, PREC_MUL)}/{k})", PREC_ATOM, 'int')
        raise CompileError(f"operator '{op}' is not supported")

    def trunc_div(self, va, vb):
        """C integer division truncates toward zero. BASIC has no integer divide, so use a
        float temporary. The 1E-5 guard fixes float rounding just below an integer; for 16-bit
        operands the smallest non-zero fraction is 1/32767, far above that guard."""
        a, b = self.simple(va), self.simple(vb)
        q = self.temp('float')
        self.emit(f"{q.ref()}={paren(a, PREC_MUL)}/{paren(b, PREC_MUL, True)}")
        qq = q.ref()
        return Ex(f"SGN({qq})*INT(ABS({qq})+1E-5)", PREC_MUL, 'int')

    def trunc_mod(self, va, vb):
        a, b = self.simple(va), self.simple(vb)
        q = self.temp('float')
        self.emit(f"{q.ref()}={paren(a, PREC_MUL)}/{paren(b, PREC_MUL, True)}")
        qq = q.ref()
        return Ex(f"{paren(a, PREC_ADD)}-{paren(b, PREC_MUL, True)}*SGN({qq})*INT(ABS({qq})+1E-5)",
                  PREC_ADD, 'int')

    def logical(self, op, anode, bnode):
        ea = self.gen(anode)
        saved, self.out = self.out, []
        eb = self.gen(bnode)
        bpre, self.out = self.out, saved
        if not bpre:                                # no statements needed: plain BASIC AND/OR
            na, nb = self.truth(ea), self.truth(eb)
            p, word = (PREC_AND, 'AND') if op == '&&' else (PREC_OR, 'OR')
            return Ex(f"{paren(na, p)} {word} {paren(nb, p, True)}", p, 'int', True)
        # The right operand needs statements, so they must run only when required.
        t = self.temp('int')
        end = self.label()
        if op == '&&':
            self.emit(f"{t.ref()}=0")
            self.emit(f"IF ({ea.text})=0 THEN GOTO {J(end)}")
        else:
            self.emit(f"{t.ref()}=-1")
            self.emit(f"IF ({ea.text})<>0 THEN GOTO {J(end)}")
        self.out.extend(bpre)
        self.emit(f"{t.ref()}={self.truth(eb).text}")
        self.place(end)
        return Ex(t.ref(), PREC_ATOM, 'int', True)

    def ternary(self, cnode, anode, bnode):
        ec = self.gen(cnode)
        result = {}

        def branch(key, node):
            result[key] = self.valx(self.gen(node))

        apre = self.capture(lambda: branch('a', anode))
        bpre = self.capture(lambda: branch('b', bnode))
        ea, eb = result['a'], result['b']
        typ = 'float' if (self.dynamic or 'float' in (ea.typ, eb.typ)) else 'int'
        t = self.temp(typ)
        else_l, end_l = self.label(), self.label()
        self.emit(f"IF ({ec.text})=0 THEN GOTO {J(else_l)}")
        self.out.extend(apre)
        self.emit(f"{t.ref()}={ea.text}")
        self.emit(f"GOTO {J(end_l)}")
        self.place(else_l)
        self.out.extend(bpre)
        self.emit(f"{t.ref()}={eb.text}")
        self.place(end_l)
        return Ex(t.ref(), PREC_ATOM, typ)

    def lvalue(self, node):
        if node[0] == 'var':
            sym = self.need(node[1])
            if sym.arr:
                raise CompileError(f"array '{node[1]}' used without an index")
            return Ex(sym.ref(), PREC_ATOM, sym.typ)
        if node[0] == 'index':
            return self.gen(node)
        raise CompileError('invalid assignment target')

    def assign(self, op, tnode, rnode):
        if op == '=' and self.dynamic and tnode[0] == 'var' and self.lookup(tnode[1]) is None:
            ev = self.valx(self.gen(rnode))            # Python/JS: first assignment creates a global
            sym = Sym(self.take(), 'float')
            self.globals[tnode[1]] = sym
            self.emit(f"{sym.ref()}={ev.text}")
            return Ex(sym.ref(), PREC_ATOM, 'float')
        ev = self.gen(rnode)
        tgt = self.lvalue(tnode)
        val = ev if op == '=' else self.binary(op[:-1], tgt, ev)
        self.emit(f"{tgt.text}={self.coerce(tgt.typ, self.valx(val)).text}")
        return tgt

    def incdec(self, op, prefix, target):
        tgt = self.lvalue(target)
        step = '+1' if op == '++' else '-1'
        if prefix:
            self.emit(f"{tgt.text}={tgt.text}{step}")
            return tgt
        t = self.temp(tgt.typ)
        self.emit(f"{t.ref()}={tgt.text}")
        self.emit(f"{tgt.text}={tgt.text}{step}")
        return Ex(t.ref(), PREC_ATOM, tgt.typ)

    def stmt_expr(self, e):
        """An expression whose value is discarded. Avoids temporaries where possible."""
        tag = e[0]
        if tag == 'assign':
            self.assign(e[1], e[2], e[3])
        elif tag == 'incdec':
            tgt = self.lvalue(e[3])
            self.emit(f"{tgt.text}={tgt.text}{'+1' if e[1] == '++' else '-1'}")
        elif tag == 'seq':
            self.stmt_expr(e[1])
            self.stmt_expr(e[2])
        else:
            self.gen(e)

    # ---- calls
    def call(self, name, args):
        if name in self.funcs:
            return self.user_call(self.funcs[name], args)
        if name in BUILTINS:
            return BUILTINS[name](self, args)
        raise CompileError(f"'{name}' was not declared in this scope")

    def user_call(self, fn, args):
        if len(args) != len(fn.params):
            raise CompileError(f"function '{fn.name}' takes {len(fn.params)} argument(s), {len(args)} given")
        vals = [self.valx(self.gen(a)) for a in args]
        if len(vals) > 1:                           # park each argument in a temporary first
            held = []
            for v in vals:
                t = self.temp(v.typ)
                self.emit(f"{t.ref()}={v.text}")
                held.append(Ex(t.ref(), PREC_ATOM, v.typ))
            vals = held
        for p, v in zip(fn.params, vals):
            self.emit(f"{p.ref()}={self.coerce(p.typ, v).text}")
        self.emit(f"GOSUB {J('F:' + fn.name)}")
        if fn.ret == 'void':
            return ZERO
        t = self.temp(fn.ret)
        self.emit(f"{t.ref()}={fn.retvar}")
        return Ex(t.ref(), PREC_ATOM, fn.ret)

    # ---- declarations and functions
    def register(self, funcs):
        for _, rtyp, name, params, body in funcs:
            if name in self.funcs:
                raise CompileError(f"redefinition of '{name}'")
            scope, plist = {}, []
            for pn, pt in params:
                if pn in scope:
                    raise CompileError(f"duplicate parameter '{pn}'")
                sym = Sym(self.take(), 'float' if self.dynamic else pt)
                scope[pn] = sym
                plist.append(sym)
            ret = 'float' if self.dynamic else rtyp
            self.funcs[name] = Func(name, ret, plist, scope, body)

    def decl(self, items):
        for name, has_dims, dims, init, typ in items:
            if name in self.scopes[-1]:
                raise CompileError(f"redefinition of '{name}'")
            if self.dynamic:
                typ = 'float'
            if has_dims or (init is not None and init[0] == 'initlist'):
                self.array_decl(name, has_dims, dims, init, typ)
            else:
                if init is None:
                    ev = ZERO
                else:
                    ev = self.valx(self.gen(init))
                if typ == 'int' and ev.const is not None and not INT_MIN <= ev.const <= INT_MAX:
                    self.warn(f"'{name}': {ev.const} does not fit a 16-bit BASIC integer (C int)")
                ev = self.coerce(typ, ev)
                sym = self.declare(name, typ)
                self.emit(f"{sym.ref()}={ev.text}")

    def array_decl(self, name, has_dims, dims, init, typ):
        if init is not None and init[0] != 'initlist':
            raise CompileError(f"array '{name}' must be initialised with a {{...}} list")
        vals = init[1] if init is not None else []
        if dims is not None:
            n = ast_const(dims)
            if n is None:
                raise CompileError("array size must be a constant expression")
            n = int(n)
        elif init is not None:
            n = len(vals)
        else:
            raise CompileError(f"array '{name}' needs a size")
        if n < 1:
            raise CompileError("array size must be positive")
        if len(vals) > n:
            raise CompileError(f"too many initializers for array '{name}'")
        sym = self.declare(name, typ, arr=True)
        self.dims.append(f"DIM {sym.ref()}({n - 1})")
        for i, v in enumerate(vals):
            self.emit(f"{sym.ref()}({i})={self.coerce(typ, self.valx(self.gen(v))).text}")

    def func_body(self, fn):
        self.cur_ret, self.cur_retvar = fn.ret, fn.retvar
        self.loops = []
        self.place('F:' + fn.name)
        self.scopes.append(dict(fn.scope))
        self.stmt(fn.body)
        self.scopes.pop()
        if not (self.out and self.out[-1] == ('s', 'RETURN')):    # no dead code after a final return
            if fn.ret != 'void':
                self.emit(f"{fn.retvar}=0")
            self.emit('RETURN')
        self.cur_ret, self.cur_retvar = None, None

    # ---- statements
    def stmt(self, s):
        tag = s[0]
        if tag == 'block':
            self.scopes.append({})
            for x in s[1]:
                self.stmt(x)
            self.scopes.pop()
        elif tag == 'expr':
            self.stmt_expr(s[1])
        elif tag == 'decl':
            self.decl(s[1])
        elif tag == 'if':
            self.if_stmt(s[1], s[2], s[3])
        elif tag == 'while':
            self.while_stmt(s[1], s[2])
        elif tag == 'dowhile':
            self.dowhile_stmt(s[1], s[2])
        elif tag == 'for':
            self.for_stmt(s[1], s[2], s[3], s[4])
        elif tag == 'return':
            self.return_stmt(s[1])
        elif tag == 'break':
            if not self.loops:
                raise CompileError("'break' statement not within a loop")
            self.emit(f"GOTO {J(self.loops[-1][0])}")
        elif tag == 'continue':
            if not self.loops:
                raise CompileError("'continue' statement not within a loop")
            self.emit(f"GOTO {J(self.loops[-1][1])}")
        elif tag == 'empty':
            pass
        else:
            raise CompileError(f"internal error: unknown statement '{tag}'")

    def if_stmt(self, cnode, thn, els):
        ec = self.gen(cnode)
        then_items = self.capture(lambda: self.stmt(thn))
        if els is None and self.opts.optimize > 0 and inlineable(then_items):
            # IF c THEN a:b:c  -- one BASIC line, no jump needed, if it fits
            joined = f"IF {ec.text} THEN " + ':'.join(t for _, t in then_items)
            if len(joined) <= 70:
                self.emit(joined)
                return
        if els is None:
            end = self.label()
            self.emit(f"IF ({ec.text})=0 THEN GOTO {J(end)}")
            self.out.extend(then_items)
            self.place(end)
            return
        else_items = self.capture(lambda: self.stmt(els))
        else_l, end = self.label(), self.label()
        self.emit(f"IF ({ec.text})=0 THEN GOTO {J(else_l)}")
        self.out.extend(then_items)
        self.emit(f"GOTO {J(end)}")
        self.place(else_l)
        self.out.extend(else_items)
        self.place(end)

    def while_stmt(self, cnode, body):
        top, end = self.label(), self.label()
        self.place(top)
        ec = self.gen(cnode)
        self.emit(f"IF ({ec.text})=0 THEN GOTO {J(end)}")
        self.loops.append((end, top))
        self.stmt(body)
        self.loops.pop()
        self.emit(f"GOTO {J(top)}")
        self.place(end)

    def dowhile_stmt(self, body, cnode):
        top, cont, end = self.label(), self.label(), self.label()
        self.place(top)
        self.loops.append((end, cont))
        self.stmt(body)
        self.loops.pop()
        self.place(cont)
        ec = self.gen(cnode)
        self.emit(f"IF ({ec.text})<>0 THEN GOTO {J(top)}")
        self.place(end)

    def for_stmt(self, init, cnode, step, body):
        self.scopes.append({})
        if self.opts.optimize > 0 and not self.dynamic:
            info = self.fast_for_info(init, cnode, step, body)
            if info is not None:
                self.fast_loop(info, body)
                self.scopes.pop()
                return
        if init is not None:
            self.stmt(init)
        top, cont, end = self.label(), self.label(), self.label()
        self.place(top)
        if cnode is not None:
            ec = self.gen(cnode)
            self.emit(f"IF ({ec.text})=0 THEN GOTO {J(end)}")
        self.loops.append((end, cont))
        self.stmt(body)
        self.loops.pop()
        self.place(cont)
        if step is not None:
            self.stmt_expr(step)
        self.emit(f"GOTO {J(top)}")
        self.place(end)
        self.scopes.pop()

    def fast_for_info(self, init, cnode, step, body):
        """If this C for loop is a plain counting loop, return what a BASIC FOR/NEXT needs.
        The conditions are strict: anything that could change the meaning of the loop
        (break, continue, return, assignments to the counter or limit, calls that might
        change the limit) keeps the general GOTO-based form."""
        outer = None
        if init is not None and init[0] == 'decl' and len(init[1]) == 1:
            name, has_dims, _, start, typ = init[1][0]
            if has_dims or start is None or start[0] == 'initlist' or typ != 'int':
                return None
        elif init is not None and init[0] == 'expr' and init[1][0] == 'assign' \
                and init[1][1] == '=' and init[1][2][0] == 'var':
            # for (i = 0; ...) with i declared earlier: the counter is copied back after NEXT
            name, start = init[1][2][1], init[1][3]
            outer = self.lookup(name)
            if outer is None or outer.arr or outer.typ != 'int':
                return None
        else:
            return None
        if cnode is None or cnode[0] != 'bin' or cnode[1] not in ('<', '<=', '>', '>=') \
                or cnode[2] != ('var', name):
            return None
        limit, op = cnode[3], cnode[1]
        if step is None:
            return None
        if step[0] == 'incdec' and step[3] == ('var', name):
            delta = 1 if step[1] == '++' else -1
        elif (step[0] == 'assign' and step[2] == ('var', name) and step[1] in ('+=', '-=')
              and isinstance(ast_const(step[3]), int) and ast_const(step[3]) > 0):
            delta = ast_const(step[3]) if step[1] == '+=' else -ast_const(step[3])
        else:
            return None
        if (delta > 0) != (op in ('<', '<=')):
            return None
        if tags_in(body, ('break', 'continue', 'return')) or modifies(body, name):
            return None
        if not ast_pure(limit):
            return None
        lc = ast_const(limit)
        if lc is not None:
            if not isinstance(lc, int):
                return None
        else:
            if limit[0] != 'var':
                return None
            sym = self.lookup(limit[1])
            if sym is None or sym.arr or sym.typ != 'int':
                return None
            if modifies(body, limit[1]):
                return None
            if lc is None and any(n[0] == 'call' for n in iter_nodes(body) if isinstance(n[0], str)):
                return None
        return name, start, op, limit, lc, delta, outer

    def fast_loop(self, info, body):
        name, start, op, limit, lc, delta, outer = info
        sv = self.valx(self.gen(start))
        sym = Sym(self.take(), 'int', fl=True)     # float storage for the BASIC FOR counter
        if lc is not None:
            end_text = str({'<': lc - 1, '<=': lc, '>': lc + 1, '>=': lc}[op])
        else:
            le = self.valx(self.gen(limit))
            end_text = {'<': f"{paren(le, PREC_ADD)}-1", '<=': le.text,
                        '>': f"{paren(le, PREC_ADD)}+1", '>=': le.text}[op]
        step_text = '' if delta == 1 else f" STEP {delta}"
        self.emit(f"FOR {sym.ref()}={sv.text} TO {end_text}{step_text}")
        self.scopes.append({name: sym})
        self.stmt(body)
        self.scopes.pop()
        self.emit(f"NEXT {sym.ref()}")
        if outer is not None:                      # C leaves the variable at its final value
            self.emit(f"{outer.ref()}={sym.ref()}")

    def return_stmt(self, e):
        if self.cur_ret is None:                    # top level: return ends the program
            if e is not None:
                self.stmt_expr(e)
            self.emit('END')
            return
        if e is not None and self.cur_ret != 'void':
            v = self.coerce(self.cur_ret, self.valx(self.gen(e)))
            self.emit(f"{self.cur_retvar}={v.text}")
        elif e is not None:
            self.stmt_expr(e)
        elif self.cur_ret != 'void':
            self.emit(f"{self.cur_retvar}=0")
        self.emit('RETURN')


# ============================================================ C64 builtins
def _ev(g, args, n, fname):
    if len(args) != n:
        raise CompileError(f"{fname}() takes {n} argument(s), {len(args)} given")
    return [g.valx(g.gen(a)) for a in args]


def _print(g, args, newline):
    parts = []
    for a in args:
        if a[0] == 'str':
            parts.append(basic_str(a[1]))
        else:
            parts.append(g.valx(g.gen(a)).text)
    body = ';'.join(parts)
    if newline:
        g.emit('PRINT ' + body if body else 'PRINT')
    else:
        g.emit(f'PRINT {body};')
    return ZERO


def _sid_addr(voice, off):
    """Address text of SID register `off` for voice 1..3 (7 registers per voice from $D400)."""
    if voice.const is not None:
        return str(54272 + 7 * (int(voice.const) - 1) + off)
    base = f"54272+7*({voice.text}-1)"
    return base if off == 0 else f"{base}+{off}"


def _sid_freq(g, voice, f):
    f = g.simple(f)
    g.emit(f"POKE {_sid_addr(voice, 0)},{f.text}-INT({f.text}/256)*256")
    g.emit(f"POKE {_sid_addr(voice, 1)},INT({f.text}/256)")
    return ZERO


def _file_io(g, args, save):
    if len(args) != 4 or args[0][0] != 'str' or args[2][0] != 'var':
        raise CompileError("usage: c64_save_array(\"NAME\", device, array, count)")
    sym = g.need(args[2][1])
    if not sym.arr:
        raise CompileError(f"'{args[2][1]}' is not an array")
    name = ''.join(c for c in args[0][1].upper() if c.isalnum())[:16] or 'DATA'
    dev = g.simple(g.valx(g.gen(args[1])))
    cnt = g.simple(g.valx(g.gen(args[3])))
    t = g.temp('int')
    tape, opened, top, end = g.label(), g.label(), g.label(), g.label()
    g.emit(f"IF {dev.text}=1 THEN GOTO {J(tape)}")
    if save:
        g.emit(f'OPEN 2,{dev.text},2,"{name},S,W"')
    else:
        g.emit(f'OPEN 2,{dev.text},2,"{name}"')
    g.emit(f"GOTO {J(opened)}")
    g.place(tape)
    g.emit(f'OPEN 2,1,{1 if save else 0},"{name}"')
    g.place(opened)
    g.emit(f"{t.ref()}=0")
    g.place(top)
    g.emit(f"IF {t.ref()}>={cnt.text} THEN GOTO {J(end)}")
    elem = f"{sym.ref()}({t.ref()})"
    g.emit(f"PRINT#2,{elem}" if save else f"INPUT#2,{elem}")
    g.emit(f"{t.ref()}={t.ref()}+1")
    g.emit(f"GOTO {J(top)}")
    g.place(end)
    g.emit("CLOSE 2")
    return ZERO


def b_print(g, a): return _print(g, a, True)
def b_write(g, a): return _print(g, a, False)


def b_cls(g, a):
    _ev(g, a, 0, 'cls')
    g.emit('PRINT CHR$(147);')
    return ZERO


def b_putchar(g, a):
    (c,) = _ev(g, a, 1, 'putchar')
    g.emit(f"PRINT CHR$({c.text});")
    return ZERO


def b_poke(g, a):
    addr, val = _ev(g, a, 2, 'poke')
    g.emit(f"POKE {paren(addr, PREC_ADD)},{paren(val, PREC_ADD)}")
    return ZERO


def b_peek(g, a):
    (addr,) = _ev(g, a, 1, 'peek')
    return Ex(f"PEEK({addr.text})", PREC_ATOM, 'int')


def b_sys(g, a):
    (addr,) = _ev(g, a, 1, 'sys')
    g.emit(f"SYS {addr.text}")
    return ZERO


def b_border(g, a):
    (c,) = _ev(g, a, 1, 'border')
    g.emit(f"POKE 53280,{c.text}")
    return ZERO


def b_background(g, a):
    (c,) = _ev(g, a, 1, 'background')
    g.emit(f"POKE 53281,{c.text}")
    return ZERO


def b_textcolor(g, a):
    (c,) = _ev(g, a, 1, 'textcolor')
    g.emit(f"POKE 646,{c.text}")
    return ZERO


def b_sid_volume(g, a):
    (v,) = _ev(g, a, 1, 'sid_volume')
    g.emit(f"POKE 54296,{v.text}")
    return ZERO


def b_sid_freq(g, a):
    voice, f = _ev(g, a, 2, 'sid_freq')
    return _sid_freq(g, voice, f)


def b_sid_hz(g, a):
    voice, hz = _ev(g, a, 2, 'sid_hz')
    reg = g.binary('*', hz, mknum(17.0275, 'float'))   # PAL clock: register = Hz * 17.0275
    return _sid_freq(g, voice, reg)


def b_sid_ctrl(g, a):
    voice, v = _ev(g, a, 2, 'sid_ctrl')
    g.emit(f"POKE {_sid_addr(voice, 4)},{v.text}")
    return ZERO


def b_sid_adsr(g, a):
    voice, ad, sr = _ev(g, a, 3, 'sid_adsr')
    g.emit(f"POKE {_sid_addr(voice, 5)},{ad.text}")
    g.emit(f"POKE {_sid_addr(voice, 6)},{sr.text}")
    return ZERO


def b_getkey(g, a):
    _ev(g, a, 0, 'getkey')
    g.emit('GET ZK$')
    t = g.temp('int')
    g.emit(f"{t.ref()}=ASC(ZK$+CHR$(0))")
    return Ex(t.ref(), PREC_ATOM, 'int')


def b_wait(g, a):
    (n,) = _ev(g, a, 1, 'wait')
    t = g.temp('float')
    top = g.label()
    g.emit(f"{t.ref()}=TI+{paren(n, PREC_ADD, True)}")
    g.place(top)
    g.emit(f"IF TI<{t.ref()} THEN GOTO {J(top)}")
    return ZERO


def b_rnd(g, a):
    (n,) = _ev(g, a, 1, 'rnd')
    return Ex(f"INT(RND(1)*{paren(n, PREC_MUL, True)})", PREC_ATOM, 'int')


def b_seed(g, a):
    _ev(g, a, 0, 'seed')
    t = g.temp('float')
    g.emit(f"{t.ref()}=RND(-TI)")
    return ZERO


def _unary_fn(basic, typ=None):
    def fn(g, a):
        (x,) = _ev(g, a, 1, basic.lower())
        return Ex(f"{basic}({x.text})", PREC_ATOM, typ or x.typ)
    return fn


def b_int(g, a):
    (x,) = _ev(g, a, 1, 'int')
    return g.to_int(x)


def b_float(g, a):
    (x,) = _ev(g, a, 1, 'float')
    return Ex(x.text, x.prec, 'float', False, x.const)


def b_save_program(g, a):
    if len(a) != 2 or a[0][0] != 'str':
        raise CompileError('usage: c64_save_program("NAME", device)')
    dev = g.valx(g.gen(a[1]))
    name = ''.join(c for c in a[0][1].upper() if c.isalnum())[:16] or 'PROGRAM'
    g.emit(f'SAVE "{name}",{dev.text}')
    return ZERO


def b_load_program(g, a):
    if len(a) != 2 or a[0][0] != 'str':
        raise CompileError('usage: c64_load_program("NAME", device)')
    dev = g.valx(g.gen(a[1]))
    name = ''.join(c for c in a[0][1].upper() if c.isalnum())[:16] or 'PROGRAM'
    g.emit(f'LOAD "{name}",{dev.text}')
    return ZERO


def b_save_array(g, a):
    return _file_io(g, a, True)


def b_load_array(g, a):
    return _file_io(g, a, False)


BUILTINS = {
    'print': b_print, 'write': b_write, 'cls': b_cls, 'putchar': b_putchar,
    'poke': b_poke, 'peek': b_peek, 'sys': b_sys,
    'border': b_border, 'background': b_background, 'textcolor': b_textcolor,
    'sid_volume': b_sid_volume, 'sid_freq': b_sid_freq, 'sid_hz': b_sid_hz,
    'sid_ctrl': b_sid_ctrl, 'sid_adsr': b_sid_adsr,
    'getkey': b_getkey, 'wait': b_wait, 'rnd': b_rnd, 'seed': b_seed,
    'sqrt': _unary_fn('SQR', 'float'), 'sin': _unary_fn('SIN', 'float'),
    'cos': _unary_fn('COS', 'float'), 'abs': _unary_fn('ABS'),
    'int': b_int, 'float': b_float,
    'c64_save_program': b_save_program, 'c64_load_program': b_load_program,
    'c64_save_array': b_save_array, 'c64_load_array': b_load_array,
}


# ============================================================ driver
def check_recursion(funcs):
    """BASIC subroutines have no per-call locals, so recursion cannot be compiled correctly."""
    calls = {}
    for name, fn in funcs.items():
        calls[name] = {n[1] for n in iter_nodes(fn.body)
                       if len(n) == 3 and n[0] == 'call' and n[1] in funcs}
    state = {}

    def visit(name, path):
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            chain = ' -> '.join(path + [name])
            raise CompileError(f"recursive call to '{name}' ({chain}): c64cc cannot compile "
                               "recursion because BASIC subroutines have no per-call locals")
        state[name] = 1
        for callee in sorted(calls[name]):
            visit(callee, path + [name])
        state[name] = 2

    for name in funcs:
        visit(name, [])


def compile_program(src, fname, opts):
    """Returns (dim_statements, items) for layout()."""
    global INT16
    INT16 = opts.int16
    toks = read_tokens(src, opts.lang, fname, opts)
    funcs, decls, stmts = parse(toks)
    g = CodeGen(opts)
    g.register(funcs)
    check_recursion(g.funcs)
    if opts.lang in ('c', 'cpp') and 'main' not in g.funcs:
        raise CompileError("undefined reference to 'main'")
    for d in decls:
        g.stmt(d)
    for s in stmts:
        g.stmt(s)
    if 'main' in g.funcs:
        g.emit(f"GOSUB {J('F:main')}")
    g.emit('END')
    for fn in g.funcs.values():
        g.func_body(fn)
    return g.dims, g.out


# ============================================================ line layout
def ends_line(text):
    """A statement that must be the last one on its BASIC line: IF...THEN takes the rest of the line."""
    return text.startswith('IF ') or ' THEN ' in text


def layout(dims, items, step=10):
    """Pack statements into numbered BASIC lines (max 80 characters each) and resolve labels."""
    groups, cur = [], None

    def new_group():
        g = {'labels': [], 'stmts': []}
        groups.append(g)
        return g

    for kind, val in [('s', d) for d in dims] + list(items):
        if kind == 'l':
            if cur is None or cur['stmts']:
                cur = new_group()
            cur['labels'].append(val)
            continue
        if len(val) > 74:
            raise CompileError("a single statement is too long for one BASIC line; "
                               "split the expression into several statements")
        if cur is None:
            cur = new_group()
        elif cur['stmts'] and len(':'.join(cur['stmts'] + [val])) + 6 > 80:
            cur = new_group()
        cur['stmts'].append(val)
        if ends_line(val):
            cur = None

    if len(groups) * step > 63999:
        raise CompileError("program needs more than 63999 BASIC line numbers; split it into smaller programs")

    labels = {}
    for i, grp in enumerate(groups):
        for lab in grp['labels']:
            labels[lab] = step * (i + 1)

    def resolve(m):
        name = m.group(1)
        if name not in labels:
            raise CompileError(f"internal error: jump to unknown label '{name}'")
        return str(labels[name])

    lines = []
    for i, grp in enumerate(groups):
        if not grp['stmts']:
            raise CompileError("internal error: label without a statement")
        text = REF_RE.sub(resolve, ':'.join(grp['stmts']))
        lines.append(f"{step * (i + 1)} {text}")
    return lines


# ============================================================ command line
class Opts:
    def __init__(self):
        self.lang = None
        self.defines = {}
        self.includes = []
        self.output = None
        self.optimize = 1
        self.int16 = False
        self.werror = False
        self.nowarn = False
        self.fname = '<input>'


class UsageError(Exception):
    pass


LANG_BY_EXT = {'.c': 'c', '.cc': 'cpp', '.cpp': 'cpp', '.cxx': 'cpp', '.c++': 'cpp',
               '.js': 'js', '.mjs': 'js', '.cjs': 'js', '.py': 'py'}
LANG_NAMES = {'c': 'c', 'c++': 'cpp', 'cpp': 'cpp', 'js': 'js', 'javascript': 'js',
              'py': 'py', 'python': 'py'}

USAGE = """Usage: c64cc [options] file

Translates C, C++, JavaScript or Python source to Commodore 64 BASIC V2.
Output is a numbered text listing; convert it to a .prg with VICE's petcat:
    petcat -w2 -o game.prg -- game.bas

Options:
  -o FILE          write output to FILE (default: <input>.bas)
  -x LANG          treat input as LANG: c, c++, js, py (default: from extension)
  -D NAME[=VALUE]  define a macro (C preprocessor)
  -I DIR           add a directory to the #include search path
  -O0              no optimisation: no FOR/NEXT conversion, no inline IF
  -O1, -O2, -Os    optimise (default)
  -mint16          C int = BASIC 16-bit integer variables (faster; overflow is an error)
  -Wall, -Wextra   enable extra warnings
  -w               suppress warnings
  -Werror          treat warnings as errors
  -v, --version    show version
  -h, --help       show this help
"""


def parse_args(argv):
    opts, inputs = Opts(), []
    i = 0

    def value(a):
        nonlocal i
        if len(a) > 2:
            return a[2:]
        i += 1
        if i >= len(argv):
            raise UsageError(f"missing argument after '{a}'")
        return argv[i]

    while i < len(argv):
        a = argv[i]
        if a in ('-h', '--help'):
            print(USAGE, end='')
            raise SystemExit(0)
        if a in ('-v', '--version'):
            print(VERSION)
            raise SystemExit(0)
        if a.startswith('-o'):
            opts.output = value(a)
        elif a.startswith('-x'):
            name = value(a).lower()
            if name not in LANG_NAMES:
                raise UsageError(f"unsupported language '{name}'")
            opts.lang = LANG_NAMES[name]
        elif a.startswith('-D'):
            name, eq, val = value(a).partition('=')
            opts.defines[name] = val if eq else '1'
        elif a.startswith('-I'):
            opts.includes.append(value(a))
        elif a == '-O0':
            opts.optimize = 0
        elif a.startswith('-O'):
            opts.optimize = 1
        elif a == '-mint16':
            opts.int16 = True
        elif a == '-Werror':
            opts.werror = True
        elif a == '-w':
            opts.nowarn = True
        elif a.startswith('-W') or a in ('-g', '-s', '-pipe') or a.startswith('-std='):
            pass
        elif a.startswith('-') and a != '-':
            raise UsageError(f"unrecognized command-line option '{a}'")
        else:
            inputs.append(a)
        i += 1
    return opts, inputs


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        opts, inputs = parse_args(argv)
    except UsageError as e:
        print(f"c64cc: error: {e}", file=sys.stderr)
        print("Usage: c64cc [options] file   (see c64cc --help)", file=sys.stderr)
        return 1
    if not inputs:
        print("c64cc: fatal error: no input files", file=sys.stderr)
        return 1
    if len(inputs) > 1:
        print("c64cc: fatal error: compile one source file at a time", file=sys.stderr)
        return 1
    path = inputs[0]
    if opts.lang is None:
        opts.lang = LANG_BY_EXT.get(os.path.splitext(path)[1].lower())
        if opts.lang is None:
            print(f"c64cc: error: {path}: unrecognised file type; use -x LANG", file=sys.stderr)
            return 1
    if opts.output is None:
        opts.output = os.path.splitext(os.path.basename(path))[0] + '.bas'
    opts.fname = path
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            src = fh.read()
    except OSError as e:
        print(f"c64cc: fatal error: {e.strerror}: '{path}'", file=sys.stderr)
        return 1
    try:
        dims, items = compile_program(src, path, opts)
        lines = layout(dims, items)
    except CompileError as e:
        where = f"{path}:{e.line}" if e.line else path
        print(f"{where}: error: {e}", file=sys.stderr)
        return 1
    text = '\n'.join(lines) + '\n'
    if len(text) > 38000:
        print(f"{path}: warning: program is {len(text)} bytes; the C64 has about 38 KB free for BASIC",
              file=sys.stderr)
    try:
        with open(opts.output, 'w', encoding='ascii', newline='\n') as fh:
            fh.write(text)
    except OSError as e:
        print(f"c64cc: fatal error: {e.strerror}: '{opts.output}'", file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
