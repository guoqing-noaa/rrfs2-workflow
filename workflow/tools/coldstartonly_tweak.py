#!/usr/bin/env python
# Aloha!
# Convert a full cycling experiment file into a coldstart-only one for the current platform:
#   - delete all DA related settings
#   - set DO_CYC=false
#   - flatten the "case ${MACHINE} in ... esac" block down to the current platform
# The original file is rewritten in place; a backup copy is saved alongside it.
import os
import re
import shutil
import subprocess
import sys
from fnmatch import fnmatch

# DA related variables, deleted wherever they are assigned
DA_VARS = {
    'DO_IODA', 'DO_JEDI', 'DO_NONVAR_CLOUD_ANA', 'DO_RADAR_REF', 'DO_HOFX', 'DO_PYDAMONITOR',
    'DO_RECENTER', 'DO_BLENDING', 'DO_SPINUP', 'DO_ENSEMBLE', 'DO_ENSMEAN_POST', 'DO_GETKF_POST',
    'GETKF_ONESTEP', 'COLDSTART_CYCS_DO_DA', 'DO_SFC_UPDATE', 'SFC_UPDATE_LOOK_BACK_HRS',
    'SFC_UPDATE_SOURCE_DIR', 'SAVE_JEDI_ANL', 'SAVE_NONVAR_CLOUD_ANA', 'USE_THE_LATEST_SATBIAS',
    'USE_CONV_SAT_INFO', 'EMPTY_OBS_SPACE_ACTION', 'SNUDGETYPES', 'PRODSWITCH_CYCS',
    'BLENDING_CYCS', 'RECENTER_CYCS', 'RECENTER_TEMPLATE', 'HYB_WGT_ENS', 'HYB_WGT_STATIC',
    'HYB_ENS_TYPE', 'HYB_ENS_PATH', 'STATIC_BEC_MODEL', 'ENS_SIZE', 'ENS_BEC_LOOK_BACK_HRS',
    'ENS_GROUP_TOT_NUM', 'ENS_METADEP_FRAC_THRESHOLD', 'ENSMEAN_GROUP_TOTAL_NUM', 'SAT_USELIST',
    'RADARREFL_TIMELEVEL', 'HOFX_FHRS', 'OBSPATH', 'OBSPATH_NSSLMOSAIC', 'OBSPATH_AIRNOW',
    'OBS_FILENAME_PATTERN', 'NODES_DA', 'NODES_JEDIVAR', 'WALLTIME_JEDIVAR', 'STARTTIME_JEDIVAR',
    'NODES_MPAS_BLEND', 'NODES_ENSMEAN', 'WALLTIME_ENSMEAN', 'NATIVE_ENSMEAN',
}
DA_PREFIXES = ('GSIBEC_', 'NODES_IODA_', 'WALLTIME_IODA_', 'STARTTIME_IODA_',
               'NODES_NONVAR_', 'WALLTIME_NONVAR_', 'STARTTIME_NONVAR_')

ASSIGN = re.compile(r'^\s*#*\s*export\s+([A-Za-z_][A-Za-z_0-9]*)=')
CASE_BEGIN = re.compile(r'^case\s+.*MACHINE.*\sin\s*$')
CASE_END = re.compile(r'^esac\s*$')
BRANCH = re.compile(r'^\s*\(?([^()]+)\)\s*$')


def is_da_var(name):
    return name in DA_VARS or name.startswith(DA_PREFIXES)


def detect_machine(tools_dir):
    machine = os.getenv('MACHINE', '')
    if not machine:
        proc = subprocess.run(
            ['bash', '-c', f'source {tools_dir}/detect_machine.sh >/dev/null 2>&1; echo "${{MACHINE}}"'],
            stdout=subprocess.PIPE, text=True)
        machine = proc.stdout.strip()
    if not machine or machine == 'UNKNOWN':
        sys.exit('ERROR: cannot determine the current platform; set MACHINE and retry')
    return machine


def backup(exp_file):
    path = f'{exp_file}.bak'
    knt = 0
    while os.path.exists(path):
        knt += 1
        path = f'{exp_file}.bak{knt:04}'
    shutil.copy2(exp_file, path)
    return path


def branch_matches(pattern, machine):
    for alt in pattern.split('|'):
        alt = alt.strip().strip('"').strip("'")
        if alt != '*' and fnmatch(machine, alt):
            return True
    return False


def flatten_case(lines, machine):
    """Replace the machine case block with the body of the branch matching `machine`."""
    begin = end = -1
    for i, line in enumerate(lines):
        if begin < 0 and CASE_BEGIN.match(line):
            begin = i
        elif begin >= 0 and CASE_END.match(line):
            end = i
            break
    if end < 0:
        return lines, 'no "case ${MACHINE} in ... esac" block found, left as is'

    body = None
    pattern = None
    in_body = False  # a branch pattern is only recognized between ');;' and the next pattern
    for line in lines[begin + 1:end]:
        if in_body:
            if line.strip() == ';;':
                in_body = False
                if body is not None:
                    break
            elif body is not None:
                body.append(line)
            continue
        found = BRANCH.match(line)
        if found:
            in_body = True
            if branch_matches(found.group(1), machine):
                pattern = found.group(1).strip().replace('"', '').replace("'", '')
                body = []
    if body is None:
        return lines, f'no branch matches "{machine}", case block left as is'

    indents = [len(ln) - len(ln.lstrip()) for ln in body if ln.strip()]
    shift = min(indents) if indents else 0
    flat = [f'# ---- {machine} settings, flattened by coldstartonly-nize.py ----\n']
    flat += [ln[shift:] if ln.strip() else ln for ln in body]
    flat += [f'# ---- end {machine} settings ----\n']
    return lines[:begin] + flat + lines[end + 1:], f'case block flattened to the "{pattern}" branch'


def main():
    if len(sys.argv) != 2:
        sys.exit(f'usage: {os.path.basename(sys.argv[0])} <exp_file>')
    exp_file = sys.argv[1]
    if not os.path.isfile(exp_file):
        sys.exit(f'ERROR: no such file: {exp_file}')

    tools_dir = os.path.dirname(os.path.abspath(__file__))
    machine = detect_machine(tools_dir)

    with open(exp_file, 'r') as infile:
        lines = infile.readlines()

    ensemble = any(re.search(r'^\s*export\s+(WGF="?(enkf|ens)"?|DO_ENSEMBLE=\s*"?true)', ln, re.I)
                   for ln in lines)

    kept = []
    removed = []
    do_cyc_done = False
    for line in lines:
        found = ASSIGN.match(line)
        name = found.group(1) if found else ''
        if name and is_da_var(name):
            removed.append(name)
            continue
        if name == 'DO_CYC' and not line.lstrip().startswith('#'):
            kept.append('export DO_CYC=false\n')
            do_cyc_done = True
            continue
        kept.append(line)

    if not do_cyc_done:
        where = next((i for i, ln in enumerate(kept) if CASE_BEGIN.match(ln)), len(kept))
        kept.insert(where, 'export DO_CYC=false\n')

    kept, case_note = flatten_case(kept, machine)

    bak = backup(exp_file)
    with open(exp_file, 'w') as outfile:
        outfile.writelines(kept)

    print(f'''Done, {exp_file} is now a coldstart-only experiment for "{machine}".
  backup of the original: {bak}
  DO_CYC=false; cycle and forecast length settings left untouched
  {case_note}
  {len(removed)} DA lines removed, {len(set(removed))} variables: {", ".join(sorted(set(removed))) or "none"}''')
    if ensemble:
        print('WARNING: this was an ensemble/DA experiment (WGF=enkf|ens or DO_ENSEMBLE=true),\n'
              '         please review the result before using it.')


if __name__ == '__main__':
    main()
