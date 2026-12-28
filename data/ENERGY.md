# Energy benchmark data

L. Candanedo (2017). [Appliances Energy Prediction](https://doi.org/10.24432/C5VC8G). UCI Machine Learning Repository.
[Repository terms](https://archive.ics.uci.edu/dataset/374/appliances+energy+prediction) identify the [CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/). Retain the attribution, license link and change description when sharing adaptations. No endorsement is implied.

Loom's energy.csv includes only date, Appliances and lights from energydata_complete.csv. We omitted weather, temperature, humidity and random variables. We converted padded integer readings in Wh to canonical decimal integers, changed quoting and record endings, and retained the 19,735 observations in their original order. Prepared CSV SHA-256 is `ab13aaf42253d7ed83069f1ef549661682023b61905b59a01a150a0f562b6b60`. To rebuild, run `python data/energy.py /path/to/archive.zip` with the [UCI download](https://archive.ics.uci.edu/static/public/374/appliances+energy+prediction.zip). The script verifies SHA-256 before parsing.

The benchmark derives date parts from timestamps, splits the calendar into a dimension, simulates a schema change, and calculates grouped Wh sums. These are benchmark fixtures only. If you import the data yourself and share an export, include this attribution with it.
