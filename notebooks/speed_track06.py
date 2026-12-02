"""Track 6 speed (D3): median and 95th-percentile time to score one link.

Run from the repository root:  python notebooks/speed_track06.py

The timing code below is the D3 handout's, unchanged. The only addition is
sample_urls: 500 hostnames from the validation split (never the test set).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from src import data, split

pool, _test = data.load_track06()
_train, valid = split.make_validation_split(pool)
sample_urls = valid["hostname"].sample(500, random_state=config.SEED).tolist()

# ---- From the D3 handout ---------------------------------------------------
import time
import numpy as np
from src.predict import predict

predict(sample_urls[0])  # load the model first so it isn't timed
times = []
for url in sample_urls:  # a few hundred validation links
    start = time.perf_counter()
    predict(url)
    times.append(time.perf_counter() - start)
print(f"median {np.median(times) * 1000:.2f} ms, 95th percentile {np.percentile(times, 95) * 1000:.2f} ms")
