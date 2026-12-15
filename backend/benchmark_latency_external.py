#!/usr/bin/env python3
"""P!CON external latency benchmark; run both modes on the backend host.
Requires the backend's existing uvicorn and websockets dependencies.
No application source edits; serve adds a logging handler at runtime.
"""
import argparse
import asyncio
import csv
import json
import logging
import math
import re
import statistics
import sys
import time
from pathlib import Path

KEYS = re.compile(r'(?:^|\s)(event_id|command_id|hat_id|reason|error)=([^\s]+)')
MESSAGES = {'Control sent to WebSocket ': 'sent', 'Control command generated ': 'generated',
            'Control discarded ': 'discarded', 'Control send failed ': 'failed',
            'Control send stopped ': 'stopped', 'Control rejected ': 'rejected'}
METRICS = ('total_ms', 'audio_ms', 'endpoint_ms', 'asr_queue_ms', 'asr_ms',
           'after_audio_ms', 'after_publish_ms')

class TraceHandler(logging.Handler):
    def __init__(self, stream):
        super().__init__(logging.INFO)
        self.stream = stream

    def emit(self, record):
        observed = time.perf_counter()
        message = record.getMessage()
        kind = next((v for k, v in MESSAGES.items() if message.startswith(k)), None)
        if kind is None:
            return
        item = {'kind': kind, 't': observed, **dict(KEYS.findall(message))}
        try:
            self.stream.write(json.dumps(item) + '\n')
            self.stream.flush()
        except Exception:
            self.handleError(record)


def serve(args):
    import uvicorn
    # A script stored outside backend/ still needs to import app.main from cwd.
    sys.path.insert(0, str(Path.cwd()))
    with args.log.open('x', encoding='utf-8', buffering=1) as stream:
        stream.write(json.dumps({'kind': 'session', 't': time.perf_counter()}) + '\n')
        handler = TraceHandler(stream)
        loggers = [logging.getLogger('app.control'), logging.getLogger('app.decision'),
                   logging.getLogger('app')]
        # app is used for control_disabled; avoid duplicate records on propagation.
        loggers[-1].addHandler(handler)
        try:
            uvicorn.run('app.main:create_app', factory=True, host=args.host,
                        port=args.port, workers=1)
        finally:
            loggers[-1].removeHandler(handler)
            handler.close()


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def delta(a, b):
    if a is None or b is None or a < b:
        return None
    return (a-b)*1000


def parse_audio(message):
    item = json.loads(message)
    payload = item['payload']
    event_id = item['event_id']
    if not isinstance(event_id, str) or not isinstance(payload, dict):
        raise ValueError('invalid event')
    end = number(payload.get('speech_end_t'))
    if end is None:
        raise ValueError('missing speech_end_t')
    return {'event_id': event_id, 'speech_end_t': end,
            'detected_at': number(payload.get('detected_at')),
            'published_at': number(item.get('published_at')),
            'audio_ms': number(payload.get('latency_ms')),
            'endpoint_ms': number(payload.get('endpoint_delay_ms')),
            'asr_queue_ms': number(payload.get('queue_wait_ms')),
            'asr_ms': number(payload.get('asr_latency_ms'))}


def read_trace(path):
    records = []
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            # Writer may be appending concurrently; ignore incomplete last line.
            if not line.endswith('\n'):
                continue
            records.append(json.loads(line))
    return records


def summarize(values):
    values = sorted(x for x in values if x is not None)
    if not values:
        return {'n': 0, 'mean': None, 'min': None, 'max': None, 'median': None, 'p95': None, 'stddev': None}
    return {'n': len(values), 'mean': statistics.mean(values), 'min': values[0],
            'max': values[-1], 'median': statistics.median(values),
            'p95': values[math.ceil(.95*len(values))-1], 'stddev': statistics.pstdev(values)}


def evaluate(events, trace, start, stop, deadline):
    selected = {k:v for k,v in events.items() if start <= v['speech_end_t'] < stop}
    generated, sent, outcomes, rejected = {}, {}, {}, {}
    for r in trace:
        t = number(r.get('t'))
        if t is None or not start <= t <= deadline:
            continue
        eid, cid, kind = r.get('event_id'), r.get('command_id'), r.get('kind')
        if not eid:
            continue
        if kind == 'rejected':
            rejected[eid] = r.get('reason', 'rejected')
        elif cid:
            key = (eid, cid)
            if kind == 'generated':
                generated[key] = r
            elif kind == 'sent':
                sent.setdefault(key, r)
            elif kind in ('discarded', 'failed', 'stopped'):
                outcomes[key] = r.get('reason', r.get('error', kind))
    rows = []
    for (eid, cid), r in sent.items():
        if eid not in selected:
            continue
        a = selected[eid]
        total = delta(r['t'], a['speech_end_t'])
        if total is None:
            continue
        rows.append({**a, 'command_id': cid, 'hat_id': r.get('hat_id'), 'sent_log_t': r['t'],
                     'total_ms': total, 'after_audio_ms': delta(r['t'], a['detected_at']),
                     'after_publish_ms': delta(r['t'], a['published_at'])})
    rows.sort(key=lambda x:x['sent_log_t'])
    matched_keys = {(r['event_id'], r['command_id']) for r in rows}
    generated_keys = {k for k in generated if k[0] in selected}
    sent_keys = {k for k in sent if k[0] in selected}
    event_ids = {r['event_id'] for r in rows}
    report = {'measurement': 'speech_end_to_success_log_ms', 'window_s': stop-start,
              'audio_events': len(selected), 'matched_commands': len(rows),
              'audio_events_with_matched_send': len(event_ids),
              'audio_events_without_matched_send': len(selected.keys()-event_ids),
              'rejected_events': sum(e in rejected for e in selected),
              'generated_commands_for_observed_events': len(generated_keys),
              'generated_without_matched_send': len(generated_keys-matched_keys),
              'explicit_failed_or_discarded_commands': sum(k in outcomes for k in generated_keys-matched_keys),
              'unmatched_send_logs_in_window': sum(k[0] not in selected for k in sent),
              'matched_event_send_logs_with_invalid_time': len(sent_keys-matched_keys),
              'metrics_ms': {k:summarize([r.get(k) for r in rows]) for k in METRICS}}
    return rows, report


async def collect(args):
    import websockets
    trace = read_trace(args.log)
    if not trace or trace[0].get('kind') != 'session':
        raise SystemExit('Trace missing session header: use serve mode first.')
    events = {}
    malformed = 0
    disconnect = None
    prefix = args.output
    csv_path = Path(str(prefix)+'.csv')
    json_path = Path(str(prefix)+'.summary.json')
    if csv_path.exists() or json_path.exists():
        raise SystemExit('Output exists. Choose a new --output prefix.')
    async with websockets.connect(args.url, open_timeout=10) as ws:
        start = time.perf_counter()
        stop = start + args.duration
        deadline = stop + args.grace
        print(f'Collecting {args.duration:g}s + {args.grace:g}s drain. Speak now.', flush=True)
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            except TimeoutError:
                break
            except websockets.exceptions.ConnectionClosed as exc:
                disconnect = str(exc)
                break
            try:
                a = parse_audio(raw)
                now = time.perf_counter()
                # Same host/monotonic clock required; reject incompatible clocks.
                if a['speech_end_t'] > now + .1 or (a['published_at'] is not None and a['published_at'] > now + .1):
                    raise RuntimeError('Incompatible monotonic clock. Run on the backend host.')
                events.setdefault(a['event_id'], a)
            except (ValueError, TypeError, KeyError):
                malformed += 1
    if disconnect:
        deadline = min(deadline, time.perf_counter())
        stop = min(stop, deadline)
    rows, report = evaluate(events, read_trace(args.log), start, stop, deadline)
    report.update({'malformed_audio_messages': malformed, 'disconnect': disconnect,
                   'requested_duration_s': args.duration, 'grace_s': args.grace})
    fields = ['event_id', 'command_id', 'hat_id', 'speech_end_t', 'detected_at',
              'published_at', 'sent_log_t', *METRICS]
    with csv_path.open('x', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with json_path.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')
    print(f'Audio events: {report["audio_events"]}, matched sends: {len(rows)}')
    print('Metric (ms)                 N       Mean        Min        Max     Median        P95')
    for metric, s in report['metrics_ms'].items():
        def fmt(k): return f'{s[k]:10.2f}' if s[k] is not None else f'{"N/A":>10}'
        print(f'{metric:24} {s["n"]:4} '+ ' '.join(fmt(k) for k in ('mean','min','max','median','p95')))
    print(f'CSV: {csv_path}\nSummary: {json_path}')
    if not rows or disconnect:
        print('WARNING: no matched sends or early disconnection; inspect trace and summary.', file=sys.stderr)
        return 2
    return 0


def positive(text):
    v = float(text)
    if not math.isfinite(v) or v <= 0:
        raise argparse.ArgumentTypeError('must be finite and > 0')
    return v


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='mode', required=True)
    s = sub.add_parser('serve', help='launch backend with external trace handler')
    s.add_argument('--log', type=Path, default=Path('control_trace.jsonl'))
    s.add_argument('--host', default='0.0.0.0')
    s.add_argument('--port', type=int, default=8000)
    c = sub.add_parser('collect', help='observe audio events and summarize latency')
    c.add_argument('--log', type=Path, default=Path('control_trace.jsonl'))
    c.add_argument('--url', default='ws://127.0.0.1:8000/ws/audio')
    c.add_argument('--duration', type=positive, default=120)
    c.add_argument('--grace', type=positive, default=5)
    c.add_argument('--output', type=Path, default=Path('latency'))
    a = p.parse_args()
    if a.mode == 'serve':
        serve(a)
        return 0
    return asyncio.run(collect(a))

if __name__ == '__main__':
    raise SystemExit(main())
