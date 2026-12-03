import time
import numpy as np
from src.predict import predict
predict(sample_urls[0]) # load the model first so it isn't timed
times = []
for url in sample_urls: # a few hundred validation links
    start = time.perf_counter()
    predict(url)
    times.append(time.perf_counter() - start)
print(f"median {np.median(times) * 1000:.2f} ms, 95th percentile {np.percentile(times, 95) * 1000:.2f} ms")