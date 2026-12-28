"""Recreate the sample from the verified upstream UCI zip. No extraction to disk."""
import csv
import hashlib
import io
from pathlib import Path
import sys
import zipfile


def prepare(path):
    archive = Path(path).read_bytes()
    if hashlib.sha256(archive).hexdigest() != 'b70182d0d0508e9abbb79306ce5c0cec34869000f8220175ac83d11dbe845401':
        raise ValueError('Unexpected archive version')
    raw = zipfile.ZipFile(io.BytesIO(archive)).read('hour.csv')
    weather = ['Clear', 'Mist', 'Light rain or snow', 'Heavy precipitation']
    with Path(__file__).with_name('bikes.csv').open('w', newline='', encoding='utf8') as out:
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow(['record', 'date', 'year', 'month', 'hour', 'weekday', 'day type',
                         'weather', 'casual', 'registered', 'rides'])
        for r in csv.DictReader(io.StringIO(raw.decode('ascii'))):
            writer.writerow([r['instant'], r['dteday'], r['dteday'][:4], r['mnth'], r['hr'],
                             'Sun Mon Tue Wed Thu Fri Sat'.split()[int(r['weekday'])],
                             'Workday' if r['workingday'] == '1' else 'Weekend or holiday',
                             weather[int(r['weathersit']) - 1], r['casual'], r['registered'], r['cnt']])


if __name__ == '__main__':
    prepare(sys.argv[1])
