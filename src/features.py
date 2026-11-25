"""Features (D1.4). One worked example is here to show the shape of a feature
function; the three features your proposal needs are yours to write.

Rules that the example follows and yours must too:

  1. A feature for one row may only use information that existed when that
     row happened. Past transactions on the same card: fine. The next
     transaction, or anything computed over the whole file: not fine.
  2. Anything learned from data (an average, a count per merchant, a
     vocabulary) is computed on the training pool only, then applied to
     validation and test. Compute it on all rows and you've used the test set.
  3. One function per feature, taking a DataFrame and returning a Series
     aligned with it. Small functions are easy to test and easy to explain
     in the report.
"""
import ipaddress
from urllib.parse import urlsplit


import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

from collections import Counter
import math

#-------TF-IDF Vecotrizer---------------

def build_tfidf_vectorizer():
    return TfidfVectorizer(
        analyzer="char", #Tells the vecotrizer to analyze characters instead of words
        ngram_range=(2, 5), #Because we set (2, 5), the vectorizer extracts all consecutive character sequences of lengths 2, 3, 4, and 5.
        min_df=3, #Because we set (2, 5), the vectorizer extracts all consecutive character sequences of lengths 2, 3, 4, and 5.
        max_features=100000, #Because we set (2, 5), the vectorizer extracts all consecutive character sequences of lengths 2, 3, 4, and 5.
        lowercase= True #Because we set (2, 5), the vectorizer extracts all consecutive character sequences of lengths 2, 3, 4, and 5.
    )


#-----CHARACTER ENCODING FOR CNN-------
import string

CHARACTERS = string.ascii_lowercase + string.digits + '.-'

MAX_LENGTH = 64
VOCAB_SIZE = len(CHARACTERS) + 1  # Extra position for unknown characters

def encode_hostname(hostname: str) -> np.ndarray:
    hostname = str(hostname).lower()
    matrix = np.zeros((MAX_LENGTH, VOCAB_SIZE), dtype=np.float32)

    for i, char in enumerate(hostname[:MAX_LENGTH]):
        if char in CHARACTERS:
            char_index = CHARACTERS.index(char)
        else:
            char_index = len(CHARACTERS)  # Unknown character

        matrix[i, char_index] = 1.0

    return matrix

#-------------CHARACTER ENCODING-----------

def encode_hostname_ids(hostname: str) -> np.ndarray:
    hostname = str(hostname).lower()
    matrix = np.zeros(MAX_LENGTH, dtype=np.int64)

    for i, char in enumerate(hostname[:MAX_LENGTH]):
        if char in CHARACTERS:
            char_index = CHARACTERS.index(char) + 2
        else:
            char_index = 1

        matrix[i] = char_index

    return matrix

#---------

#--------------DECISION TREE HELPER FUNCTIONS-----------------
#This gives our decision tree eight numerical features derived exclusively from the hostname.
def hostname_length(hostname: str) -> int:
    return len(hostname)


def digit_count(hostname: str) -> int:
    return sum(char.isdigit() for char in hostname)


def hyphen_count(hostname: str) -> int:
    return hostname.count("-")


def dot_count(hostname: str) -> int:
    return hostname.count(".")

def digit_ratio(hostname: str) -> float:
    if hostname_length(hostname) == 0:
        return 0.0

    return digit_count(hostname) / hostname_length(hostname)

def hostname_entropy(hostname: str) -> float:
    H = 0.0
    letters_frequency = Counter(hostname)

    for i in letters_frequency:
        p = letters_frequency[i] / len(hostname)
        H -= p * math.log2(p)

    return H

def build_tree_features(hostnames) -> pd.DataFrame:
    hosts = pd.Series(hostnames).reset_index(drop=True)

    out = pd.DataFrame()

    out["length"] = hosts.map(hostname_length)
    out["digit_count"] = hosts.map(digit_count)
    out["hyphen_count"] = hosts.map(hyphen_count)
    out["dot_count"] = hosts.map(dot_count)
    out["digit_ratio"] = hosts.map(digit_ratio)
    out["entropy"] = hosts.map(hostname_entropy)

    df = pd.DataFrame({"url": hosts})

    out["subdomain_count"] = subdomain_count(df)
    out["is_ip"] = host_is_ip_address(df)

    return out
#----------------------------

def example_amount_is_round(df: pd.DataFrame, amount_col: str = "amt") -> pd.Series:
    """1 if the amount is a whole number of dollars, else 0.

    The example, not a feature you should rely on. It shows the shape: one
    row in, one value out, nothing looked up from other rows, so there is no
    way for it to see the future.
    """
    amount = df[amount_col].astype("float64")
    return (np.isclose(amount, np.round(amount))).astype("int8")


# TODO D1.4: write at least three features of your own below, one function
# each, and say in the report why each should help and why it can't see the
# future. If your track works with text (Track 6), write the function that
# turns a hostname into model input here instead, and explain what it keeps
# and what it throws away.

def _hostname(url) -> str:

    if not isinstance(url, str) or not url.strip():
        return ""
    url = url.strip()
    if "://" not in url:
        url = "http://" + url
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def subdomain_count(df: pd.DataFrame, url_col: str = "url") -> pd.Series:
    hosts = df[url_col].map(_hostname)
    dots = (hosts.str.count(r"\.") - 1).clip(lower=0).fillna(0)
    dots[host_is_ip_address(df, url_col) == 1] = 0
    return dots.astype("int16")


def host_is_ip_address(df: pd.DataFrame, url_col: str = "url") -> pd.Series:
    def is_ip(host: str) -> int:
        try:
            ipaddress.ip_address(host)
            return 1
        except ValueError:
            return 0

    return df[url_col].map(_hostname).map(is_ip).astype("int8")


REDIRECT_DEPTH_CAP = 10


def redirect_chain_depth(df: pd.DataFrame, depth_col: str = "redirect_depth") -> pd.Series:
    depth = pd.to_numeric(df[depth_col], errors="coerce").fillna(0)
    return depth.clip(lower=0, upper=REDIRECT_DEPTH_CAP).astype("int16")



def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Assemble the feature table your model trains on.

    Call your feature functions here so that the notebook, the tests and
    predict() all build features the same way. Start with the example and
    replace it as you go.
    """
    out = pd.DataFrame(index=df.index)
    # TODO D1.4: replace the example with your features.
    if "amt" in df.columns:
        out["amount_is_round"] = example_amount_is_round(df)
    return out