#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 RdWing
#
# z63patch - Nikon Z6III Modifications
# AGPLv3 Open Source. Use is subject to license terms.
# DO NOT ALTER OR REMOVE COPYRIGHT NOTICES OR THIS FILE HEADER.
#
# @package z63patch
# @license AGPLv3 License (https://opensource.org/licenses/AGPL-3.0)
#
#   Copyright (C) 2026 RdWing
#
"""Independent check of an arm-time safety-gate candidate (S1 to S6, or a composed stage such as
s7-h265 through z63patch/verify_gate.py) against stock C2.01.

    tools/verify_arm_time.py STOCK_MAIN CANDIDATE_MAIN --stage s2
Exit 0 and a JSON summary when accepted; exit 2 with the reason when rejected."""
import argparse
import json
import os
from pathlib import Path
import sys
for _i, _a in enumerate(sys.argv[1:]):
    if _a == '--target' and _i + 2 < len(sys.argv):
        os.environ['Z63_TARGET'] = sys.argv[_i + 2]
    elif _a.startswith('--target='):
        os.environ['Z63_TARGET'] = _a.split('=', 1)[1]
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from z63patch.verify_arm_time import STAGES,verify,TARGET
from z63patch import verify_gate
from z63patch.gate import STAGES as COMPOSED

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('original',type=Path);p.add_argument('candidate',type=Path)
p.add_argument('--stage',choices=STAGES+COMPOSED,required=True)
p.add_argument('--target',choices=('c201','c200'),default=TARGET)
p.add_argument('--unpinned',action='store_true',help='verify structural/safety rules without a pinned recipe')
p.add_argument('--manifest',type=Path,help='build manifest.json for unpinned verification')
a=p.parse_args()
try:
    if a.stage in COMPOSED:
        kw={}
        if a.unpinned:
            if not a.manifest:raise ValueError('--unpinned requires --manifest')
            from z63patch import gate as _G
            kw=dict(recipe_data=_G.recipe(json.loads(a.manifest.read_text())),pinned=False)
        out=verify_gate.verify(a.original.read_bytes(),a.candidate.read_bytes(),a.stage,**kw)
    else:
        out=verify(a.original.read_bytes(),a.candidate.read_bytes(),a.stage)
    print(json.dumps(out,indent=2))
except (OSError,ValueError) as e:p.exit(2,str(e)+'\n')
