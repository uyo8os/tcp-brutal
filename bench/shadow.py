#!/usr/bin/env python3
"""Modify a disposable v2.0.4 copy. Count eligible repairs, but never send them."""
from pathlib import Path
import sys

path = Path(sys.argv[1]) / 'brutal_repair.c'
source = path.read_text()
begin = source.index('        int status;')
end = source.index('        r->copy = NULL;',begin) + len('        r->copy = NULL;')
path.write_text(source[:begin] + '        atomic_inc(&copies); // shadow: would submit here' + source[end:])
