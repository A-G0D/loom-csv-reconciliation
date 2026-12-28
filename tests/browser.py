"""Drive an isolated loopback installation using external Playwright and Chromium."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def run(path, interpreter, chromium):
    facts = b'\xef\xbb\xbfkey,units,note\r\n A ,2,"abc\r\ndef"\r\na,-3,x\r\n,4,z\r\nNA,1,n\r\n001,,y\r\n'
    dim = b'code,zone\na,East\nA,West\n,Blank\nNA,South\n1,North\n'
    (path/'facts.csv').write_bytes(facts)
    (path/'lookup.csv').write_bytes(dim)
    proc = subprocess.Popen([interpreter, 'service.py', '--port', '0', '--db', str(path/'scratch.sqlite')],
                            cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        url = proc.stdout.readline().strip()
        assert url.startswith('http://127.0.0.1:')
        for headers in [{'Host':'example.invalid'}, {'Origin':'https://example.invalid','X-Loom':'1',
                                                    'Content-Type':'application/json'}]:
            try:
                urlopen(Request(url+'catalog', data=b'{}', headers=headers))
                raise AssertionError('Accepted foreign request')
            except HTTPError as err:
                assert err.code == 403
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chromium, headless=True)
            pg = b.new_page(viewport={'width':1300,'height':900})
            pg.set_default_timeout(10000)
            errors=[]
            pg.on('pageerror', lambda err: errors.append(str(err)))
            pg.on('request', lambda req: errors.append(req.url) if not req.url.startswith(url) else None)
            pg.goto(url)
            loc = pg.locator

            def click(selector):
                loc(selector).click()
                loc('main:not([inert])').wait_for()

            def act(name):
                click(f'[data-action="{name}"]')

            def upload(name, raw, new=True):
                if new:
                    click('#import')
                loc('#file').set_input_files(dict(name=name+'.csv', mimeType='text/csv', buffer=raw))
                act('save')

            expect(loc('#result')).to_contain_text('305,784')
            assert loc('.bits').count()==3 and loc('.skip').count()==2
            click('#result details:first-of-type summary')
            expect(loc('#result')).to_contain_text('Projected data and indexes')
            assert 'NaN' not in loc('#result').inner_text()
            click('#catalog')
            upload('bad', b'k,k\na,a')
            expect(loc('#warning')).to_contain_text('Duplicate')
            click('.close')
            upload('Sales', facts)
            act('facts:3:1')
            upload('Zones', dim)
            act('lookup:4:1')
            loc('#fold').select_option('fold')
            act('audit')
            expect(loc('#review')).to_contain_text('Excess rows avoided')
            act('join')
            expect(loc('#status')).to_contain_text('Choose or hold')
            loc('input[name=d0][value="2"]').check()
            act('join')
            loc('#group').select_option('lookup.zone')
            loc('#budget').select_option('0')
            click('#run')
            expect(loc('#result')).to_contain_text('Exact match')
            assert [r.replace("\n","") for r in loc(".results tbody tr").all_inner_texts()]==['∅\t\t4\t4','South\t\t1\t1','West\t\t-1\t-1']
            assert loc("#value").is_disabled()
            loc('#group').select_option('key')
            assert loc('[data-action=export]').is_disabled()
            click('#catalog')
            act('new:3:1')
            upload('Update',b'key,units,extra\nb,unknown,text',False)
            expect(loc('#dialogBody')).to_contain_text('Changes since v1')
            expect(loc('#dialogBody')).to_contain_text('Removed note')
            loc('#revision').select_option('1')
            expect(loc('#dialogBody')).to_contain_text('5 rows')
            click('.close')
            pg.reload()
            expect(loc('#result')).to_contain_text('West')
            click('#history')
            act('replay:0')
            expect(loc('#result')).to_contain_text('West')
            pg.set_viewport_size({'width':375,'height':810})
            assert pg.evaluate('document.documentElement.scrollWidth <= innerWidth')
            with pg.expect_download() as event:
                act('export')
            output = path/'out.zip'
            event.value.save_as(output)
            with ZipFile(output) as z:
                receipt=json.loads(z.read('manifest.json'))
                assert receipt['recipe']['spec']['refs'][0]['rev']==1
                assert receipt['audit']['matched']==3
                assert json.loads(z.read('reference.json'))==[[None,4],['South',1],['West',-1]]
            digest=subprocess.check_output([interpreter,'workflow.py',str(output),str(path/'facts.csv'),
                                            str(path/'lookup.csv')], cwd=ROOT,text=True).strip()
            expect(loc('#result code')).to_have_text(digest)
            assert not errors, errors
            print('PASS', b.version, 'isolated browser upload, review, revision, replay, 375px, ZIP, CLI', digest)
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == '__main__':
    args=argparse.ArgumentParser()
    args.add_argument('--python',default=sys.executable)
    args.add_argument('--chromium',default='/usr/bin/chromium')
    options=args.parse_args()
    with tempfile.TemporaryDirectory() as td:
        run(Path(td),options.python,options.chromium)
