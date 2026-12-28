# Bike Sharing sample

[H. Fanaee-T (2013), Bike Sharing, UCI Machine Learning Repository](https://doi.org/10.24432/C5W894).
The [repository record](https://archive.ics.uci.edu/dataset/275/bike-sharing-dataset)
licenses this dataset under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
This attribution and license also apply to the adapted bikes.csv. Keep credit,
link the license and identify further changes when sharing adaptations.
No endorsement is implied.

The sample contains all 17,379 aggregate hourly rows in hour.csv from Washington,
DC's Capital Bikeshare, 2011–12. The archive readme and actual row count agree,
despite the landing page reporting 17,389 instances. No individual trips or
rider identifiers are included. We selected columns, expanded the year, renamed
fields and mapped weekday, working day and weather codes to short English labels.
Clear includes partly cloudy conditions. Weekend or holiday includes public
holidays. Rides equals casual plus registered rentals.

To reproduce, download the [UCI archive](https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip)
and run `python data/prepare.py path/to/archive.zip` from the project root.
The script pins the input SHA-256 and never fetches data at runtime.
b89df4650d5c975f8359144762ec9cacd821949977c1cab8940b068eac298b46  data/bikes.csv

Loom further projects bikes.csv into hourly rentals and one record per date.
The demo joins these tables and aggregates the result. In a run export, this
notice concerns only the bundled sample or derivations thereof. Other imported
datasets remain subject to their own rights and attribution requirements.
