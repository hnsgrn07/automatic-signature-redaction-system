"""Safety check before the CLI demo: refuse sealed TEST documents (SHA-256 in sample.csv).

  python cli_guard.py INPUT [OUTDIR]   (INPUT = a PDF or a folder, searched recursively;
                                        OUTDIR = an earlier run there is renamed, not deleted)

Exit code 0 = OK to run, 2 = a sealed test document was found (nothing is run), 1 = no PDFs.
Dev documents are allowed but listed, because the rules were tuned on them.
"""
import csv, hashlib, os, sys, time

SAMPLE = os.path.join(os.environ.get('THESIS_ROOT', r'D:\Thesis'), 'baguio_corpus_sample', 'sample.csv')


def pdfs(path):
    if os.path.isfile(path):
        return [path] if path.lower().endswith('.pdf') else []
    out = []
    for root, _, files in os.walk(path):
        out += [os.path.join(root, f) for f in files if f.lower().endswith('.pdf')]
    return sorted(out)


def main():
    src = sys.argv[1]
    files = pdfs(src)
    if not files:
        print(f'No PDF files found in {src}')
        return 1
    split = {}
    if os.path.exists(SAMPLE):
        for r in csv.DictReader(open(SAMPLE, encoding='utf-8')):
            split[r['sha256']] = r['split']
    test, dev = [], []
    for f in files:
        s = split.get(hashlib.sha256(open(f, 'rb').read()).hexdigest())
        if s == 'test':
            test.append(f)
        elif s == 'dev':
            dev.append(f)
    print(f'{len(files)} PDF(s) in {src}')
    if test:
        print('\nREFUSED: sealed TEST document(s) - the test set is opened only once, for the final run:')
        for f in test:
            print('   ', f)
        return 2
    if dev:
        print('\nNote: development-set document(s); the rules were tuned on these:')
        for f in dev:
            print('   ', f)
    # optional: OUTDIR (used by the VS Code run configurations, which always write to the same folder).
    # An earlier run there is RENAMED with its time stamp, never deleted.
    if len(sys.argv) > 2 and os.path.isdir(sys.argv[2]) and os.listdir(sys.argv[2]):
        old = sys.argv[2].rstrip('\\/')
        stamp = time.strftime('%Y%m%d_%H%M%S', time.localtime(os.path.getmtime(old)))
        new = f'{old}_{stamp}'
        k = 2
        while os.path.exists(new):
            new, k = f'{old}_{stamp}_{k}', k + 1
        os.rename(old, new)
        print(f'\nEarlier run kept as {new}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
