"""Live demo: a local web page that runs the redaction pipeline on one PDF and shows every step.

  set DOCTR_CACHE_DIR=D:\\doctr-cache
  D:\\doctr-env\\Scripts\\python.exe scripts\\demo\\demo_server.py [--port 8765] [--no-browser]

DocTR is loaded and warmed up once at start-up, so the first run in front of an audience is fast.
The page lists the PDFs in <THESIS_ROOT>\\demo\\unseen (portal ordinances that are NOT in the
399-document corpus, so the system has never seen them) and also accepts a dropped-in PDF.

For each run it shows: a short timeline (one line per stage with its time, up to Done); the anchors,
signature boxes and kept printed names (full / staff / margin signatures each in its own colour);
before / after; the automatic check of the output file; and the redacted PDF to download.
Each signature gets a before / after close-up in a list of what was redacted. Fix before download: the reviewer can drag a box over a missed signature or click a wrong
box to remove it; the original is then redacted again and verified (POST /api/job/<id>/revise).
Printed names (and titles) of the signatories stay visible: they are cut out of each black box
(scripts/pipeline/names.py, revision 2026-12-01). Only the redacted PDF can be downloaded.
--no-marks redacts full signatures only (the demo as it was before round v1.1).
Digital (typed / exported) PDFs are redacted with digital.redact_digital: 'flatten' (default, image-only output)
or 'keep text' (chosen on the page).
Sealed TEST documents (by SHA-256 in sample.csv) are refused. Outputs: <THESIS_ROOT>\\demo\\runs\\.
Listens on 127.0.0.1 only.
"""
import argparse, csv, hashlib, json, os, re, sys, threading, time, traceback, uuid, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'pipeline'))

import cv2
import pymupdf

from paths import thesis_path
from ingest import load_pages, page_scan, to_gray, to_rgb, px_to_pt
from anchors import find_anchors
from detect import detect
from marks import detect_marks
from digital import redact_digital
from redact import redact_pdf, verify, PAD_IN, PAGE_WIDTH_IN
from names import name_rects, plan_page

DEMO_DIR = thesis_path('demo', 'unseen')
UPLOAD_DIR = thesis_path('demo', 'uploads')
RUNS_DIR = thesis_path('demo', 'runs')
SAMPLE_CSV = thesis_path('baguio_corpus_sample', 'sample.csv')
VIEW_W = 900            # width of page images shown in the browser
MAX_UPLOAD = 60 * 1024 * 1024

OCR_ENGINE = None
GPU_LOCK = threading.Lock()
JOBS = {}
SPLIT_BY_HASH = {}


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def load_splits():
    if os.path.exists(SAMPLE_CSV):
        for r in csv.DictReader(open(SAMPLE_CSV, encoding='utf-8')):
            SPLIT_BY_HASH[r['sha256']] = r['split']


def provenance(path):
    split = SPLIT_BY_HASH.get(sha256_bytes(open(path, 'rb').read()))
    return {'test': 'sealed test document', 'dev': 'dev set (rules were tuned on it)'}.get(split, 'never seen by the system')


def bgr(rgb):
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def save_view(img_bgr, path, width=VIEW_W):
    h, w = img_bgr.shape[:2]
    if w > width:
        img_bgr = cv2.resize(img_bgr, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(path, img_bgr)


USE_MARKS = True
TYPE_NAMES = {'full': 'full signature', 'staff': 'staff signature', 'margin': 'margin signature'}
TYPE_BGR = {'full': (40, 170, 40), 'staff': (170, 60, 150), 'margin': (200, 110, 30)}   # green, purple, blue
STAFF_ANCHOR_BGR = (150, 110, 190)
NAME_KEPT_BGR = (200, 170, 0)     # teal: printed name kept visible


REVIEW_BGR = (40, 40, 220)        # red: box added by the reviewer
REMOVED_BGR = (150, 150, 150)     # grey: box removed by the reviewer
CLOSEUP_MARGIN_IN = 0.2           # margin around a signature in its before / after close-up
CLOSEUP_W = 360
EDIT_W = 2000                     # editing view resolution (zoom)


def box_label(box, labels):
    """(printed name, title) kept inside a signature box, as read by OCR ('' when none)."""
    hit = lambda r: r[0] < box[2] and box[0] < r[2] and r[1] < box[3] and box[1] < r[3]
    hits = sorted((l for l in labels if hit(l['rect'])), key=lambda l: (l['rect'][1], l['rect'][0]))
    names = [l for l in hits if l['kind'] == 'name'] or [l for l in hits if l['kind'] == 'words']
    if names and names[0]['kind'] == 'words':          # word by word: the words on the first row
        row = names[0]['rect']
        names = [l for l in names if l['rect'][1] < row[3] and row[1] < l['rect'][3]]
        name = ' '.join(l['text'] for l in sorted(names, key=lambda l: l['rect'][0]))
    else:
        name = names[0]['text'] if names else ''
    titles = [l['text'] for l in hits if l['kind'] == 'title']
    return name, ' '.join(titles)


def closeup(img, box, ppi):
    H, W = img.shape[:2]
    m = CLOSEUP_MARGIN_IN * ppi
    x0, y0 = max(0, int(box[0] - m)), max(0, int(box[1] - m))
    x1, y1 = min(W, int(box[2] + m)), min(H, int(box[3] + m))
    return img[y0:y1, x0:x1]


def finish(job, step, T):
    """Stages 4-5 and everything shown on the page, from job['work'] (the signature list after any review):
    redact, verify, page views, the close-ups and the list of redacted signatures, result.json."""
    w = job['work']
    out, pdf_path, n, not_scan, mode = job['dir'], w['pdf'], w['n'], w['not_scan'], w['mode']
    scans = w.get('scans') or load_pages(pdf_path)
    active = [s for s in w['sigs'] if not s['removed']]
    boxes, types = {}, {}
    for s in active:
        boxes.setdefault(s['page'], []).append(s['box'])
        types.setdefault(s['page'], []).append(s['type'])
    black, kept, named = {}, {}, {}
    for i in boxes:
        W, H = scans[i]['pix'].width, scans[i]['pix'].height
        black[i], kept[i], named[i] = plan_page(boxes[i], w['keeps'][i], PAD_IN * W / PAGE_WIDTH_IN, W, H)
    for s in active:                                   # name kept inside this box?
        s['name_kept'] = named[s['page']][[id(b) for b in boxes[s['page']]].index(id(s['box']))]
    nsig = len(active)
    n_named = sum(s['name_kept'] for s in active)

    red = os.path.join(out, 'redacted.pdf')
    red_msg = (f'Stage 4 - Redacted: {nsig} signature(s) blacked out'
               + (f', {n_named} printed name(s) kept visible' if n_named else ''))
    vstats = {}
    if not_scan:
        t = time.perf_counter()
        done, ok, problems, vstats = redact_digital(pdf_path, red, black, mode=mode, scans=scans, pad_in=0)
        T['redact'] = time.perf_counter() - t       # includes its verification (one call)
        step(red_msg + (' (flattened to images)' if mode == 'flatten' else ' (text kept selectable)'))
    else:
        t = time.perf_counter()
        done = redact_pdf(pdf_path, red, black, pad_in=0)
        T['redact'] = time.perf_counter() - t
        step(red_msg)
        t = time.perf_counter()
        ok, problems, vstats = verify(pdf_path, red, done)
        T['verify'] = time.perf_counter() - t
    step('Stage 5 - Verified: ' + ('passed' if ok else 'FAILED - ' + '; '.join(problems)))
    t_done = time.perf_counter() - job['t0']
    # system time, accumulating: a review continues the timeline after the last Done, so it grows with the processing
    # of each review (not with the reviewer's editing time); tile and Done line show the timeline time
    pipeline_s = t_done
    job['offset'] = t_done

    by_type = {k: sum(1 for s in active if s['type'] == k) for k in TYPE_NAMES}
    rev = w.get('rev', 0)
    res = dict(file=os.path.basename(pdf_path), provenance=job['provenance'], pages=n, signatures=nsig,
               by_type=by_type, marks=USE_MARKS, names_kept=n_named, warnings=w['warnings'], text_pages=w['text_pages'],
               ok=ok, problems=problems, timings={k: round(v, 2) for k, v in T.items()},
               pipeline_s=round(pipeline_s, 2), verify=vstats, views=[], sigs=[], rev=rev,
               review=dict(added=sum(1 for s in w['sigs'] if s['source'] == 'reviewer' and not s['removed']),
                           removed=sum(1 for s in w['sigs'] if s['source'] == 'system' and s['removed'])),
               downloads=dict(redacted='redacted.pdf'), sizes_kb=dict(redacted=os.path.getsize(red) // 1024),
               review_s=round(job.get('review_s', 0.0), 1))
    if not_scan:
        res.update(scope='digital', digital_mode=mode, not_scan=not_scan)
        with pymupdf.open(red) as d_red:
            res['out_text_chars'] = sum(len(pg.get_text().strip()) for pg in d_red)
    else:
        res['scope'] = 'scanned'

    # ---- page views (every page with a signature, also removed / added ones) and close-ups
    show = sorted({s['page'] for s in w['sigs']}) or [n - 1]
    with pymupdf.open(red) as d_red:
        for i in show:
            sc = scans[i]
            W, H = sc['pix'].width, sc['pix'].height
            ppi = W / PAGE_WIDTH_IN
            orig = bgr(to_rgb(sc['pix']))
            over = orig.copy()
            for a in w['pages'][i]['anchors']:
                x0, y0, x1, y1 = (int(v) for v in a['box'])
                cv2.rectangle(over, (x0, y0), (x1, y1), (20, 120, 230), 3)
            for a in w['pages'][i]['staff']:
                x0, y0, x1, y1 = (int(v) for v in a['box'])
                cv2.rectangle(over, (x0, y0), (x1, y1), STAFF_ANCHOR_BGR, 2)
            for s in w['sigs']:
                if s['page'] != i:
                    continue
                b = s['box']
                col = REMOVED_BGR if s['removed'] else REVIEW_BGR if s['source'] == 'reviewer' else TYPE_BGR[s['type']]
                cv2.rectangle(over, (b[0], b[1]), (b[2], b[3]), col, 5 if s['type'] == 'full' else 4)
                if s['removed']:
                    cv2.line(over, (b[0], b[1]), (b[2], b[3]), col, 3)
                    cv2.line(over, (b[0], b[3]), (b[2], b[1]), col, 3)
            for k in kept.get(i, []):
                cv2.rectangle(over, (k[0], k[1]), (k[2], k[3]), NAME_KEPT_BGR, 2)
            save_view(over, os.path.join(out, f'p{i + 1}_found.png'))
            # the editing view: the page with the anchors only, sharp enough to zoom in; the page draws
            # the signature boxes itself, so a removed box disappears at once
            base = orig.copy()
            for a in w['pages'][i]['anchors']:
                x0, y0, x1, y1 = (int(v) for v in a['box'])
                cv2.rectangle(base, (x0, y0), (x1, y1), (20, 120, 230), 3)
            for a in w['pages'][i]['staff']:
                x0, y0, x1, y1 = (int(v) for v in a['box'])
                cv2.rectangle(base, (x0, y0), (x1, y1), STAFF_ANCHOR_BGR, 2)
            save_view(base, os.path.join(out, f'p{i + 1}_page.png'), width=EDIT_W)
            if not_scan:
                zoom = 1 / sc['to_pt'][2]
                after = bgr(to_rgb(d_red[i].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)))
            else:
                after = bgr(to_rgb(page_scan(d_red, d_red[i])['pix']))
            if after.shape[:2] != orig.shape[:2]:
                after = cv2.resize(after, (W, H), interpolation=cv2.INTER_AREA)
            save_view(after, os.path.join(out, f'p{i + 1}_after.png'))
            res['views'].append(dict(page=i + 1, found=f'p{i + 1}_found.png', after=f'p{i + 1}_after.png', size=[W, H],
                                     base=f'p{i + 1}_page.png',
                                     kept_n=[[k[0] / W, k[1] / H, k[2] / W, k[3] / H] for k in kept.get(i, [])],
                                     counts={k: types.get(i, []).count(k) for k in TYPE_NAMES},
                                     names_kept=sum(named.get(i, []))))
            for s in w['sigs']:
                if s['page'] != i:
                    continue
                b = s['box']
                e = dict(id=s['id'], page=i + 1, type=s['type'], source=s['source'], removed=s['removed'],
                         name_kept=bool(s.get('name_kept')) and not s['removed'],
                         box_n=[b[0] / W, b[1] / H, b[2] / W, b[3] / H])
                e['name'], e['title'] = box_label(b, w['labels'][i])
                save_view(closeup(orig, b, ppi), os.path.join(out, f's{s["id"]}_before.png'), width=CLOSEUP_W)
                e['before'] = f's{s["id"]}_before.png'
                if not s['removed']:
                    save_view(closeup(after, b, ppi), os.path.join(out, f's{s["id"]}_after.png'), width=CLOSEUP_W)
                    e['after'] = f's{s["id"]}_after.png'
                res['sigs'].append(e)
    with open(os.path.join(out, 'result.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
    job['result'] = json.loads(json.dumps(res, default=lambda o: o.item() if hasattr(o, 'item') else str(o)))
    step(f'Done - {pipeline_s:.1f} s system time for {n} page(s)', t=t_done)
    w.pop('scans', None)


def run_job(job, pdf_path):
    def step(msg, t=None):
        job['log'].append(dict(t=round(time.perf_counter() - job['t0'] if t is None else t, 2), msg=msg))
    T = dict(ingest=0.0, ocr=0.0, detect=0.0, redact=0.0, verify=0.0)
    with GPU_LOCK:
        job['t0'] = time.perf_counter()
        job['state'] = 'running'
        try:
            # ---- stage 1: load the document
            t = time.perf_counter()
            scans = load_pages(pdf_path)
            T['ingest'] = time.perf_counter() - t
            n = len(scans)
            not_scan = [i + 1 for i, sc in enumerate(scans) if sc['method'] != 'extracted']
            with pymupdf.open(pdf_path) as d_:
                text_pages = [i + 1 for i, pg in enumerate(d_) if pg.get_text().strip()]
            mode = 'keep_text' if job.get('digital') == 'keep_text' else 'flatten'
            step(f'Stage 1 - Document loaded: {n} page(s), '
                 + ('scanned' if not not_scan else 'digital (typed / exported) PDF'))

            # ---- stage 2: read the text (OCR)
            recs = []
            for s in scans:
                rec, dt = OCR_ENGINE.page_record(s['pix'])
                T['ocr'] += dt
                recs.append(rec)
            step(f'Stage 2 - Text read (OCR): {sum(len(l["words"]) for r in recs for l in r["lines"])} words')

            # ---- stage 3: find the signatures (and the printed names to keep)
            t = time.perf_counter()
            sigs, keeps, labels, pages = [], {}, {}, []
            for i, (s, rec) in enumerate(zip(scans, recs)):
                gray = to_gray(s['pix'])
                anc = find_anchors(rec)
                dets = detect(gray, rec, anchors=anc)
                mk, sanc = detect_marks(gray, rec, dets, anchors=anc) if USE_MARKS else ([], [])
                labels[i] = []
                keeps[i] = name_rects(rec, anc, sanc, [d['box'] for d in dets], labels=labels[i])
                for typ, b in ([('full', d['box']) for d in dets] +
                               [(m['type'].replace('_signature', ''), m['box']) for m in mk]):
                    sigs.append(dict(id=len(sigs) + 1, page=i, box=[int(v) for v in b], type=typ,
                                     source='system', removed=False))
                pages.append(dict(anchors=[dict(box=a['box']) for a in anc], staff=[dict(box=a['box']) for a in sanc]))
            T['detect'] = time.perf_counter() - t
            by_type = {k: sum(1 for s in sigs if s['type'] == k) for k in TYPE_NAMES}
            step(f'Stage 3 - Signatures found: {by_type["full"]} full'
                 + (f', {by_type["staff"]} staff, {by_type["margin"]} margin' if USE_MARKS else ''))

            # scope notices (shown on the page): this system was built and tested on scanned Baguio City ordinances
            warnings = []
            if not any(pg['anchors'] for pg in pages):
                warnings.append('no_anchors')
            if by_type['full'] == 0:
                warnings.append('no_full_signature')
            job['work'] = dict(pdf=pdf_path, n=n, not_scan=not_scan, mode=mode, text_pages=text_pages, sigs=sigs,
                               keeps=keeps, labels=labels, pages=pages, warnings=warnings, scans=scans, rev=0)
            finish(job, step, T)
            job['state'] = 'done'
        except Exception as e:
            job['state'] = 'error'
            job['error'] = f'{type(e).__name__}: {e}'
            step('ERROR ' + job['error'])
            traceback.print_exc()


def revise_job(job, add, remove, restore=frozenset(), edit_s=0.0):
    """Reviewer edits ('fix before download'): add boxes (missed signatures), remove boxes (wrong ones);
    then redact the ORIGINAL again with the edited list and verify. No OCR or detection is re-run."""
    def step(msg, t=None):
        job['log'].append(dict(t=round(time.perf_counter() - job['t0'] if t is None else t, 2), msg=msg))
    with GPU_LOCK:
        # the timeline (system time) continues after the last Done with the processing of this review; the
        # reviewer's editing time (result on screen -> Apply, measured by the page) is reported separately and is
        # NOT added to the system time
        job['t0'] = time.perf_counter() - job.get('offset', 0.0)
        job['review_s'] = job.get('review_s', 0.0) + edit_s
        job['state'] = 'running'
        try:
            w = job['work']
            w['scans'] = load_pages(w['pdf'])
            n_add = n_rm = 0
            for s in w['sigs']:
                if s['id'] in remove and not s['removed']:
                    s['removed'] = True          # a reviewer box removed again is dropped below
                    n_rm += 1
            for a in add:
                i = a['page'] - 1
                W, H = w['scans'][i]['pix'].width, w['scans'][i]['pix'].height
                fx0, fy0, fx1, fy1 = a['box']
                b = [int(min(fx0, fx1) * W), int(min(fy0, fy1) * H), int(max(fx0, fx1) * W), int(max(fy0, fy1) * H)]
                w['sigs'].append(dict(id=max([s['id'] for s in w['sigs']] + [0]) + 1, page=i, box=b, type='reviewer',
                                      source='reviewer', removed=False))
                n_add += 1
            n_back = 0
            for s in w['sigs']:
                if s['id'] in restore and s['removed'] and s['source'] == 'system':
                    s['removed'] = False
                    n_back += 1
            w['sigs'] = [s for s in w['sigs'] if not (s['source'] == 'reviewer' and s['removed'])]
            w['rev'] = w.get('rev', 0) + 1
            step(f'Review {w["rev"]} - {n_add} box(es) added, {n_rm} removed'
                 + (f', {n_back} restored' if n_back else '') + f' by the reviewer (editing {edit_s:.1f} s, not counted'
                 ' in the system time); redacting the original again')
            finish(job, step, dict(ingest=0.0, ocr=0.0, detect=0.0, redact=0.0, verify=0.0))
            job['state'] = 'done'
        except Exception as e:
            job['state'] = 'error'
            job['error'] = f'{type(e).__name__}: {e}'
            step('ERROR ' + job['error'])
            traceback.print_exc()


def start_job(pdf_path, display_name, digital='flatten'):
    prov = provenance(pdf_path)
    if prov == 'sealed test document':
        return None, 'This is a sealed TEST document. It is not used before the single final test run.'
    jid = time.strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex[:6]
    d = os.path.join(RUNS_DIR, jid)
    os.makedirs(d)
    with open(pdf_path, 'rb') as fi, open(os.path.join(d, 'original.pdf'), 'wb') as fo:
        fo.write(fi.read())
    job = dict(id=jid, dir=d, name=display_name, provenance=prov, state='queued', log=[], result=None, error=None,
               t0=time.perf_counter(), digital='keep_text' if digital == 'keep_text' else 'flatten',
               started=time.strftime('%H:%M:%S'))
    JOBS[jid] = job
    threading.Thread(target=run_job, args=(job, os.path.join(d, 'original.pdf')), daemon=True).start()
    return jid, None


def demo_docs():
    out = []
    if os.path.isdir(DEMO_DIR):
        for f in sorted(os.listdir(DEMO_DIR)):
            if f.lower().endswith('.pdf'):
                with pymupdf.open(os.path.join(DEMO_DIR, f)) as doc:
                    out.append(dict(name=f, pages=len(doc)))
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/':
            return self.send(200, open(os.path.join(HERE, 'demo_page.html'), 'rb').read(), 'text/html; charset=utf-8')
        if u.path == '/api/docs':
            return self.send(200, dict(docs=demo_docs(), device=OCR_ENGINE.device, device_name=OCR_ENGINE.device_name))
        if u.path == '/api/jobs':
            # session history: every run since the server started, newest first
            def summary(j):
                r = j['result'] or {}
                return dict(id=j['id'], name=j['name'], started=j.get('started', ''), state=j['state'],
                            ok=r.get('ok'), warnings=r.get('warnings', []), by_type=r.get('by_type'),
                            pages=r.get('pages'), scope=r.get('scope'), review=r.get('review'))
            return self.send(200, dict(jobs=[summary(j) for j in reversed(list(JOBS.values()))]))
        m = re.fullmatch(r'/api/job/([\w]+)', u.path)
        if m and m.group(1) in JOBS:
            j = JOBS[m.group(1)]
            return self.send(200, {k: j[k] for k in ('id', 'name', 'provenance', 'state', 'log', 'result', 'error')})
        m = re.fullmatch(r'/files/([\w]+)/([\w.\-]+)', u.path)
        if m and m.group(1) in JOBS:
            p = os.path.join(JOBS[m.group(1)]['dir'], m.group(2))
            if os.path.isfile(p) and (p.endswith('.png') or m.group(2) == 'redacted.pdf'):
                ctype = 'image/png' if p.endswith('.png') else 'application/pdf'
                return self.send(200, open(p, 'rb').read(), ctype)
        self.send(404, dict(error='not found'))

    def do_POST(self):
        u = urlparse(self.path)
        m = re.fullmatch(r'/api/job/([\w]+)/revise', u.path)
        if m:
            j = JOBS.get(m.group(1))
            if not j or j['state'] != 'done' or 'work' not in j:
                return self.send(409, dict(error='this run cannot be revised now'))
            try:
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0) or 0)) or b'{}')
                n = j['work']['n']
                add = [dict(page=int(a['page']), box=[min(1.0, max(0.0, float(v))) for v in a['box']])
                       for a in body.get('add', [])]
                if any(not 1 <= a['page'] <= n or len(a['box']) != 4 for a in add):
                    raise ValueError('bad page or box')
                remove = {int(x) for x in body.get('remove', [])}
                edit_s = min(24 * 3600.0, max(0.0, float(body.get('edit_s', 0.0))))
                restore = {int(x) for x in body.get('restore', [])}
            except Exception as e:
                return self.send(400, dict(error=f'bad request: {e}'))
            sigs = j['work']['sigs']
            remove = {x['id'] for x in sigs if x['id'] in remove and not x['removed']}       # only real changes
            restore = {x['id'] for x in sigs if x['id'] in restore and x['removed'] and x['source'] == 'system'}
            if not add and not remove and not restore:
                return self.send(400, dict(error='nothing to change'))
            j['state'] = 'queued'
            threading.Thread(target=revise_job, args=(j, add, remove, restore, edit_s), daemon=True).start()
            return self.send(200, dict(job=j['id']))
        digital = parse_qs(u.query).get('digital', ['flatten'])[0]
        if u.path == '/api/run':
            name = os.path.basename(parse_qs(u.query).get('name', [''])[0])
            p = os.path.join(DEMO_DIR, name)
            if not name or not os.path.isfile(p):
                return self.send(404, dict(error='no such demo document'))
            jid, err = start_job(p, name, digital)
        elif u.path == '/api/upload':
            n = int(self.headers.get('Content-Length', 0))
            if n <= 0 or n > MAX_UPLOAD:
                return self.send(400, dict(error='empty or too large (limit 60 MB)'))
            data = self.rfile.read(n)
            if not data.startswith(b'%PDF'):
                return self.send(400, dict(error='not a PDF'))
            name = re.sub(r'[^\w.\-]', '_', os.path.basename(unquote(self.headers.get('X-Filename', 'upload.pdf'))))
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            p = os.path.join(UPLOAD_DIR, f'{sha256_bytes(data)[:12]}_{name}')
            with open(p, 'wb') as f:
                f.write(data)
            jid, err = start_job(p, name, digital)
        else:
            return self.send(404, dict(error='not found'))
        if err:
            return self.send(403, dict(error=err))
        self.send(200, dict(job=jid))


def main():
    global OCR_ENGINE
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--cpu', action='store_true')
    ap.add_argument('--no-marks', action='store_true', help='full signatures only (skip staff/margin signatures)')
    args = ap.parse_args()
    global USE_MARKS
    USE_MARKS = not args.no_marks
    from redact_cli import OCR
    load_splits()
    os.makedirs(RUNS_DIR, exist_ok=True)
    print('Loading DocTR ...', flush=True)
    OCR_ENGINE = OCR(cpu=args.cpu)
    t = time.perf_counter()
    blank = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1275, 1950), False)
    blank.set_rect(blank.irect, (255, 255, 255))
    OCR_ENGINE.page_record(blank)       # warm-up: first GPU call is slow
    print(f'DocTR on {OCR_ENGINE.device} ({OCR_ENGINE.device_name}); import {OCR_ENGINE.import_s:.1f}s, '
          f'load {OCR_ENGINE.load_s:.1f}s, warm-up {time.perf_counter() - t:.1f}s', flush=True)
    srv = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    url = f'http://127.0.0.1:{args.port}/'
    print(f'Demo ready: {url}   (Ctrl+C to stop)', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
