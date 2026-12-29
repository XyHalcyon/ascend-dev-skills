"""Read-only S0 management probe. A mapping is never an exclusive-use grant."""
import datetime
from pathlib import Path
import re
import subprocess
import time


def _read(path):
    try:
        with Path(path).open(errors='replace') as src:
            return src.read(1024 * 1024)
    except OSError:
        return ''


def _identifier(cgroups):
    match = re.search(r'/(?:docker-|cri-containerd-|crio-)?([0-9a-f]{64})(?:\.scope)?(?:/|$)',
                      cgroups, re.M | re.I)
    return match[1].lower() if match else ''


def candidates(raw, self_id, visible):
    """Report possible holders for host verification. Never signal a host PID."""
    result = []
    for block in re.split(r'(?m)(?=^\s*ns_id\s+\d+)', raw):
        head = re.match(r'\s*ns_id\s+(\d+)\s+identify\s+([0-9a-f]+)\s+'
                        r'root_tgid\s+(\d+)\s+dev_num\s+(\d+)\b', block, re.I)
        if not head or int(head[1]) >= 128:
            continue
        uid = head[2].lower()
        pairs = re.findall(r'(?m)^[ \t]*(\d+)[ \t]+(\d+)[ \t]*$', block)
        ids = sorted({int(p[1]) for p in pairs})
        if not ids or len(ids) != int(head[4]):
            continue
        relation = 'unknown'
        if self_id and 12 <= len(uid) <= 64:
            relation = 'self' if self_id.startswith(uid) else 'other'
        result.append(dict(ns_id=int(head[1]), identify=uid[:12], root_tgid=int(head[3]),
                           relation=relation, udevids=ids,
                           same_numbered_nodes=sorted(set(visible).intersection(ids))))
    return result


def _details(code, error):
    data = dict(status='BLOCKED', reason=code, error=' '.join(error.split())[-360:],
                workloads_started=0)
    if code == 'DEVICE_IN_USE':
        devs = sorted(int(m[1]) for p in Path('/dev').glob('davinci*')
                      if (m := re.fullmatch(r'davinci(\d+)', p.name)))
        own = _identifier(_read('/proc/self/cgroup'))
        rows = candidates(_read('/proc/uda/namespace_node'), own, devs)
        data.update(dcmi=-8020, device_nodes=devs, container=own[:12] or None,
                    namespace_candidates=rows,
                    next_action='Verify root_tgid and device assignment on the host. '
                                'Wait for normal release, then repeat online diagnose.')
    return data


def probe():
    try:
        proc = subprocess.run(['npu-smi','info','-m'], capture_output=True,
                              text=True, errors='replace', timeout=20, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return _details('TIMEOUT', 'mapping query timed out'), None
    except OSError as exc:
        return _details('TOOL_UNAVAILABLE', str(exc)), None
    err = proc.stdout + '\n' + proc.stderr
    if re.search(r'(?<!\d)-8020(?!\d)', err):
        return _details('DEVICE_IN_USE', err), None
    if proc.returncode or not proc.stdout.strip():
        return _details('QUERY_FAILED', err or f'empty mapping, exit {proc.returncode}'), None
    if not re.search(r'\bchip\s+logic\s+id\b', proc.stdout, re.I) or not re.search(
            r'(?m)^[ \t|]*\d+[ \t|]+\d+[ \t|]+\d+[ \t|]+\S', proc.stdout):
        return _details('UNRECOGNIZED_MAPPING', err), None
    return dict(status='MAPPING_AVAILABLE', workloads_started=0,
                next_action='Check discovery, health and exclusive access before launching.'), proc.stdout


class Unavailable(ValueError):
    def __init__(self, report):
        self.report = report
        super().__init__('live mapping unavailable ' + report['reason'] + ' ' + report['error'])


def mapping():
    report, raw = probe()
    if raw is None:
        raise Unavailable(report)
    return raw


def diagnose(wait_seconds=0):
    if not 0 <= wait_seconds <= 900:
        raise ValueError('wait-seconds out of range (0..900)')
    start = time.monotonic()
    attempts = 0
    while True:
        report, _ = probe()
        attempts += 1
        report.update(attempts=attempts, checked_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
        tick = attempts * 30
        if report.get('reason') != 'DEVICE_IN_USE' or tick > wait_seconds:
            return report
        # Schedule from the first query so a 30 s budget includes the second check.
        delay = start + tick - time.monotonic()
        if delay <= 0:
            return report
        time.sleep(delay)
