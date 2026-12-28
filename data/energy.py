"""Extract only timestamp and indoor energy measurements from UCI 374."""
import csv
from hashlib import sha256
import io
from pathlib import Path
import sys
from zipfile import ZipFile

raw = Path(sys.argv[1]).read_bytes()
if sha256(raw).hexdigest() != '2fccf354445d886e7917620b0195db1f3e3e34d5a067a93b844694a4c561255a':
    raise ValueError('Unexpected archive digest')
with ZipFile(io.BytesIO(raw)) as z, z.open('energydata_complete.csv') as src:
    reader = csv.DictReader(io.TextIOWrapper(src, encoding='utf8', newline=''))
    with Path(__file__).with_name('energy.csv').open('w', encoding='utf8', newline='') as out:
        w = csv.writer(out, lineterminator='\n')
        w.writerow(['date','Appliances','lights'])
        for row in reader:
            w.writerow([row['date'], int(row['Appliances']), int(row['lights'])])
