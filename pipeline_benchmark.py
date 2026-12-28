"""Cold HTTP pipeline benchmark on Linux. Does not import any Loom code."""
import argparse
from contextlib import closing
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from urllib.request import Request, urlopen
from zipfile import ZipFile
import os

ROOT = Path(__file__).resolve().parent
WEEK = ('Mon','Tue','Wed','Thu','Fri','Sat','Sun')
CASES = [(h, 131072) for h in (0, 1, 5, 13, 24)] + [(13, 0)]


def elapsed(start):
    return (perf_counter_ns()-start)/1e6


def encode(rows):
    text = io.StringIO(newline='')
    csv.writer(text, lineterminator='\n').writerows(rows)
    return text.getvalue().encode()


def tables(path):
    days = {}
    v1 = [['day','hour','minute','appliances']]
    v2 = [['wh','minute','day','hour','lights']]
    with path.open(encoding='utf-8', newline='') as f:
        for stamp, appliances, lights in list(csv.reader(f))[1:]:
            t = datetime.fromisoformat(stamp)
            day = t.date().isoformat()
            days[day] = (WEEK[t.weekday()], t.month)
            v1.append([day,t.hour,t.minute,appliances])
            v2.append([appliances,f'm{t.minute:02}',day,t.hour,lights])
    return [(encode(v1), encode([['date','weekday'], *[[d,w] for d,(w,m) in days.items()]])),
            (encode(v2), encode([['weekday','month','date'], *[[w,m,d] for d,(w,m) in days.items()]]))]


def read(raw):
    return list(csv.reader(io.StringIO(raw.decode(), newline='')))


def oracle(raws, threshold, revision):
    """Separate SQL over source files. No catalog, column engine, or joined CSV input."""
    start = perf_counter_ns()
    with closing(sqlite3.connect(':memory:')) as db:
        facts, dim = [read(b)[1:] for b in raws]
        db.executescript('CREATE TABLE f(day TEXT, hour INTEGER, wh INTEGER) STRICT;'
                         'CREATE TABLE d(day TEXT UNIQUE, weekday TEXT) STRICT;')
        if revision == 1:
            f = ((r[0],r[1],r[3]) for r in facts)
            d = ((r[0],r[1]) for r in dim)
        else:
            f = ((r[2],r[3],r[0]) for r in facts)
            d = ((r[2],r[0]) for r in dim)
        db.executemany('INSERT INTO f VALUES(?,?,?)', f)
        db.executemany('INSERT INTO d VALUES(?,?)', d)
        db.commit()
        load = elapsed(start)
        q = perf_counter_ns()
        groups = list(db.execute('SELECT weekday,sum(wh) FROM f JOIN d USING(day) '
                                 'WHERE hour < ? GROUP BY weekday ORDER BY weekday', (threshold,)))
        ms = elapsed(q)
        members = list(db.execute('SELECT f.rowid,d.rowid,d.weekday,f.hour '
                                  'FROM f JOIN d USING(day) ORDER BY f.rowid'))
    places = {name:i for i,(name,_) in enumerate(groups,1)}
    parents = [[str(i),str(j),str(places[w]) if h < threshold else ''] for i,j,w,h in members]
    rows = [facts[i-1]+dim[j-1] for i,j,_,_ in members]
    assert len(rows)==len(facts)
    return groups, rows, parents, dict(load=load, direct_join_group=ms)


def post(url, route, body):
    req = Request(url+'/'+route, data=json.dumps(body).encode(),
                  headers={'Content-Type':'application/json','X-Loom':'1','Origin':url})
    with urlopen(req, timeout=60) as response:
        raw = response.read()
    return raw if route=='export' else json.loads(raw)


def rss(pid):
    values = {}
    for line in Path(f'/proc/{pid}/status').read_text().splitlines():
        if line.startswith(('VmRSS:', 'VmHWM:')):
            name, value, unit = line.split()
            assert unit=='kB'
            values[name[:-1]]=int(value)*1024
    return values


def trial(root, versions, rev, threshold, budget):
    metric = 'appliances' if rev==1 else 'wh'
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        db = directory/'test.sqlite'
        # Fixture preparation is excluded. Every timed import reads its own file.
        for v,raws in enumerate(versions[:rev],1):
            for i,raw in enumerate(raws):
                (directory/f'{v}-{i}.csv').write_bytes(raw)
        times = {}
        start = perf_counter_ns()
        proc = subprocess.Popen([sys.executable,'service.py','--port','0','--db',str(db)],
                                cwd=root, stdout=subprocess.PIPE, text=True)
        try:
            url = proc.stdout.readline().strip().rstrip('/')
            assert url.startswith('http://127.0.0.1:')
            times['startup']=elapsed(start)
            idle = rss(proc.pid)
            active = perf_counter_ns()
            refs = []
            for v,raws in enumerate(versions[:rev],1):
                mark = perf_counter_ns()
                for i,raw in enumerate(raws):
                    opts = dict(title=('Meters','Days')[i]) if v==1 else dict(id=refs[i]['id'],base=v-1)
                    text = (directory/f'{v}-{i}.csv').read_bytes().decode()
                    saved = post(url,'import',dict(csv=text,**opts))
                    detail = post(url,'version',saved)
                    ref = detail['ref']
                    assert ref['rev']==v and ref['sha256']==sha256(raw).hexdigest()
                    if v==1:
                        refs.append(ref)
                    else:
                        assert ref['schema']!=refs[i]['schema']
                        if i==0:
                            assert any(c['field']=='type' and c['name']=='minute'
                                       for c in detail['diff']['changed'])
                        refs[i]=ref
                times[f'import_v{v}']=elapsed(mark)
            join = dict(foreign='day',lookup='date',fold=False,unmatched='keep')
            spec = dict(refs=refs,join=join,choices=[])
            q = dict(op='sum',metric=metric,group='lookup.weekday',
                     filters=[['hour','<',str(threshold)]])
            mark = perf_counter_ns()
            audit = post(url,'audit',dict(refs=refs,join=join))
            times['audit']=elapsed(mark)
            assert not audit['issues'] and not audit['missing']
            mark = perf_counter_ns()
            relation = post(url,'join',dict(spec=spec))
            times['join']=elapsed(mark)
            mark = perf_counter_ns()
            run = post(url,'query',dict(spec=spec,query=q,budget=budget))
            times['query_request']=elapsed(mark)
            mark = perf_counter_ns()
            archive = post(url,'export',dict(digest=run['digest']))
            with (directory/'out.zip').open('wb') as f:
                f.write(archive)
                f.flush()
                os.fsync(f.fileno())
            end = perf_counter_ns()
            times.update(export_sync=(end-mark)/1e6, pipeline=(end-active)/1e6, cold=(end-start)/1e6)
            peak = rss(proc.pid)['VmHWM']
        finally:
            proc.terminate()
            proc.wait(timeout=10)
        catalog_size = db.stat().st_size
    result = run['result']
    timing, stats = result['timing'], result['storage']
    times.update(build=timing['build'], sqlite_load=timing['load'],
                 warm_compressed=timing['compressed'], warm_sqlite=timing['sqlite'])
    groups, rows, parents, direct = oracle(versions[rev-1], threshold, rev)
    matched = sum(bool(row[2]) for row in parents)
    assert relation['audit']['matched']==len(rows) and result['plan']['matched']==matched
    assert result['data']==result['reference']==[[k,str(v)] for k,v in groups]
    assert timing['indexObjects'] <= stats['reserved'] <= budget
    with ZipFile(io.BytesIO(archive)) as z:
        blob = z.read('manifest.json')
        assert sha256(blob).hexdigest()==run['digest']
        manifest = json.loads(blob)
        assert manifest['recipe']['spec']==spec and manifest['recipe']['query']==q
        assert manifest['recipe']['budget']==budget
        for k,v in manifest['hashes'].items():
            assert sha256(z.read(k)).hexdigest()==v
        assert json.loads(z.read('reference.json'))==[list(row) for row in groups]
        assert read(z.read('results.csv'))[1:]==result['data']
        assert read(z.read('parents.csv'))[1:]==parents
        assert read(z.read('joined.csv'))[1:]==rows
        assert len(read(z.read('exceptions.csv')))==1
        joined = z.getinfo('joined.csv').file_size
    memory = dict(inputs=sum(map(len,versions[rev-1])),joined=joined,zip=len(archive),
                  catalog=catalog_size,data=stats['payload'],index=stats['index'],
                  logical_total=stats['payload']+stats['index'],reserved=stats['reserved'],
                  data_objects=timing.get('baseObjects'),index_objects=timing['indexObjects'],
                  idle_rss=idle['VmRSS'],peak_rss=peak)
    return dict(ms=times, direct_sqlite_ms=direct, bytes=memory, selected=matched,
                groups=groups, rows=len(rows), manifest=run['digest'], trace=result['plan']['trace'])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--baseline', type=Path, help='Directory containing the prior source checkout')
    p.add_argument('--trials', default=3, type=int)
    p.add_argument('--input',type=Path, default=ROOT/'data/energy.csv')
    args = p.parse_args()
    if not __debug__ or args.trials < 1:
        p.error('Use an unoptimized interpreter and at least one trial.')
    versions = tables(args.input)
    builds = [('candidate',ROOT)]
    if args.baseline:
        builds.insert(0,('baseline',args.baseline.resolve()))
    report = dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
                  platform=platform.system(),arch=platform.machine(),
                  data=sha256(args.input.read_bytes()).hexdigest(),cases=[])
    for i,(limit,budget) in enumerate(CASES):
        for rev in (1,2):
            samples = []
            case = dict(revision=rev,below=limit,budget=budget,samples=samples)
            for j in range(args.trials):
                for name,root in (builds if (i+rev+j)%2 else reversed(builds)):
                    r = trial(root,versions,rev,limit,budget)
                    samples.append(dict(build=name,trial=j+1,**r))
            for key in ('selected','rows','groups','trace'):
                assert all(s[key]==samples[0][key] for s in samples)
                case[key] = samples[0][key]
                for s in samples:
                    del s[key]
            for name,_ in builds:
                assert len({s['manifest'] for s in samples if s['build']==name})==1
            report['cases'].append(case)
            print(f'Passed v{rev}, hour < {limit}, {budget} bytes',file=sys.stderr,flush=True)
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
