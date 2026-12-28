"""Project the verified external archive into the four benchmark fields."""
import csv
from hashlib import sha256
import io
from pathlib import Path
import sys
from zipfile import ZipFile

raw = Path(sys.argv[1]).read_bytes()
if sha256(raw).hexdigest() != '139e9908f0a3544bb222386855c9ce107e96467306bb8e4ce936aab59e7baac4':
    raise ValueError('Unexpected Seoul archive')
with ZipFile(io.BytesIO(raw)) as z:
    rows = csv.DictReader(io.StringIO(z.read('SeoulBikeData.csv').decode('latin-1')))
    with Path(__file__).with_name('seoul.csv').open('w', encoding='utf8', newline='') as f:
        out = csv.writer(f, lineterminator='\n')
        out.writerow(['date', 'hour', 'rentals', 'season'])
        for r in rows:
            out.writerow([r['Date'], r['Hour'], r['Rented Bike Count'], r['Seasons']])
