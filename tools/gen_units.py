"""Generate vscp/units_generated.py from vscp-classes XML unit tables.

Usage (developer machine, one-time per upstream sync):
    python tools/gen_units.py --xml-dir <dir-with-class_*.xml> --out vscp/units_generated.py
    python tools/gen_units.py --download --out vscp/units_generated.py

The generator fetches class_10..14_measurement.xml + class_15_data.xml
(or reads them from --xml-dir), parses <unit> conversion pairs
(conversion: unit->base, conversion0: base->unit, math.js '{{{val}}}'
expressions), reduces each to a (scale, offset) pair evaluated through the
base unit, and emits a plain-Python table. No XML, no network, no eval needed
at runtime — units_generated.py is committed like any other source file.

Only linear conversions (scale + offset) are supported; anything else marks
the unit non-convertible. Units already flagged convertible="false" in the
XML are emitted as non-convertible without parsing.
"""
import argparse
import re
import sys
import urllib.request
from xml.etree import ElementTree as ET

BASE_URL = ('https://raw.githubusercontent.com/grodansparadis/vscp-classes'
            '/master/classes/')
FILES = ['class_10_measurement.xml', 'class_11_measurement.xml',
         'class_12_measurement.xml', 'class_13_measurement.xml',
         'class_14_measurement.xml', 'class_15_data.xml']
CLASS_OF = {'class_10_measurement.xml': 10, 'class_11_measurement.xml': 11,
            'class_12_measurement.xml': 12, 'class_13_measurement.xml': 13,
            'class_14_measurement.xml': 14, 'class_15_data.xml': 15}

VAR = re.compile(r'\{\{\{val\}\}\}')


def _to_py(expr):
    """math.js '{{{val}}}' expression -> python expression over v.

    Args:
        expr: math.js expression using {{{val}}}.

    Returns:
        str: Equivalent Python expression.

    Raises:
        ValueError: When the expression is not a linear arithmetic form.
    """
    e = VAR.sub('v', expr.strip())
    e = e.replace('^', '**')
    if not re.fullmatch(r'[0-9v+\-*/.() eE]+', e):
        raise ValueError('non-linear expression: %r' % expr)
    return e


def _fit(expr, base_expr):
    """Reduce conversion pair to (scale, offset): base == scale*v + offset.

    conversion0 maps unit->base, conversion maps base->unit. Both must be
    linear and mutual inverses; the pair is solved by evaluating at v=0,1.

    Args:
        expr: base -> unit expression.
        base_expr: unit -> base expression.

    Returns:
        tuple: (scale, offset).

    Raises:
        ValueError: When an expression cannot be evaluated or the pair is
            not mutually inverse.
    """
    fwd = _to_py(expr)       # base -> unit
    bwd = _to_py(base_expr)   # unit -> base
    g = {'__builtins__': {}}
    try:
        b0 = eval(compile(bwd, '<c0>', 'eval'), g, {'v': 0.0})
        b1 = eval(compile(bwd, '<c0>', 'eval'), g, {'v': 1.0})
        f0 = eval(compile(fwd, '<c0>', 'eval'), g, {'v': 0.0})
        f1 = eval(compile(fwd, '<c0>', 'eval'), g, {'v': 1.0})
    except Exception as exc:
        raise ValueError('cannot evaluate: %r / %r (%s)' % (expr, base_expr, exc))
    scale, offset = b1 - b0, b0
    # cross-check: fwd must be the inverse of bwd
    if abs((f1 - f0) * scale - 1.0) > 1e-9 or abs(scale * f0 + offset) > 1e-9 * max(1.0, abs(offset)):
        raise ValueError('not mutual inverses: %r / %r' % (expr, base_expr))
    return scale, offset


def _clean_symbol(text):
    if text is None:
        return ''
    return text.replace('Â', '').strip()


def parse_file(path_or_url, class_id):
    """Parses one vscp-classes XML file into {(class, type, unit): record}.

    Args:
        path_or_url: Local XML path or http(s) URL.
        class_id: VSCP class id assigned to every parsed type.

    Returns:
        dict: (class_id, type_id, unit_id) -> {'name', 'symbol',
        'convertible', 'scale', 'offset'}.
    """
    if path_or_url.startswith('http'):
        with urllib.request.urlopen(path_or_url, timeout=30) as r:
            data = r.read()
    else:
        with open(path_or_url, 'rb') as f:
            data = f.read()
    root = ET.fromstring(data)
    out = {}
    for t in root.iter('type'):
        tid = int(t.get('id'))
        units_el = t.find('units')
        if units_el is None:
            continue
        for u in units_el:
            uid = int(u.get('id'))
            conv = (u.get('conversion') or '').strip()
            conv0 = (u.get('conversion0') or '').strip()
            flag = (u.get('convertible') or '').strip().lower()
            convertible = flag != 'false'
            scale = offset = None
            if convertible and conv and conv0:
                try:
                    if conv == '{{{val}}}' and conv0 == '{{{val}}}':
                        scale, offset = 1.0, 0.0
                    else:
                        scale, offset = _fit(conv, conv0)
                except ValueError:
                    convertible = False
            elif convertible and not (conv and conv0):
                convertible = False
            out[(class_id, tid, uid)] = {
                'name': (u.get('name') or '').strip(),
                'symbol': _clean_symbol(u.get('symbol-ascii')),
                'convertible': convertible,
                'scale': scale, 'offset': offset,
            }
    return out


def main(argv=None):
    """CLI entry: builds the unit table and writes units_generated.py.

    Args:
        argv: Command-line arguments (None = sys.argv[1:]).

    Returns:
        int: Process exit code.
    """
    ap = argparse.ArgumentParser(description='Generate vscp/units_generated.py from vscp-classes XML')
    ap.add_argument('--xml-dir', default=None)
    ap.add_argument('--download', action='store_true')
    ap.add_argument('--out', default='vscp/units_generated.py')
    ap.add_argument('--sha', default='', help='upstream commit SHA for header')
    args = ap.parse_args(argv)

    table = {}
    for fname in FILES:
        cid = CLASS_OF[fname]
        if args.download or not args.xml_dir:
            src = BASE_URL + fname
        else:
            src = args.xml_dir.rstrip('/\\') + '/' + fname
        table.update(parse_file(src, cid))

    lines = ['"""Generated unit conversion table (DO NOT EDIT BY HAND).',
             '',
             'Source: vscp-classes/classes/class_{10..14}_measurement.xml + class_15_data.xml',
             'Upstream SHA: %s' % (args.sha or 'unknown - see generator invocation'),
             'Generator: tools/gen_units.py (scale/offset pairs through the SI base unit).',
             'Runtime: vscp/units.py convert() - no XML, no network, no eval.',
             '',
             '@file units_generated.py',
             '@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki',
             '@license SPDX-License-Identifier: MIT',
             '"""',
             '',
             'UNITS = {']
    for key in sorted(table):
        e = table[key]
        lines.append('    %r: {' % (key,))
        lines.append("        'name': %r," % e['name'])
        lines.append("        'symbol': %r," % e['symbol'])
        lines.append("        'convertible': %r," % e['convertible'])
        if e['convertible']:
            lines.append("        'scale': %r, 'offset': %r," % (e['scale'], e['offset']))
        else:
            lines.append("        'scale': None, 'offset': None,")
        lines.append('    },')
    lines.append('}')
    lines.append('')
    with open(args.out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    conv = sum(1 for e in table.values() if e['convertible'])
    print('wrote %s: %d entries (%d convertible)' % (args.out, len(table), conv))
    return 0


if __name__ == '__main__':
    sys.exit(main())
