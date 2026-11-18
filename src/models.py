"""Models. The trivial baseline is provided; everything else is yours (D2).

The trivial baseline calls every row legitimate. Its purpose is to be scored
with your metric and with accuracy, side by side, so that the gap is on the
page before you train anything real (D1.5).
"""

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset
from src.features import encode_hostname

#CHARACTER-CNN (MAIN MODEL)

class CharCNN(nn.Module):
  def __init__(self, vocab_size = 39):
    super().__init__()

    self.conv1 = nn.Conv1d(
      in_channels= vocab_size,
      out_channels= 64,
      kernel_size= 3, #meaining it will go 3 row by 3 row
      padding =1
    )

    self.relu = nn.ReLU()
    self.pool = nn.MaxPool1d(kernel_size=2)

    self.conv2 = nn.Conv1d(
      in_channels= 64,
      out_channels= 128,
      kernel_size= 3,
      padding = 1
    )

    self.flatten = nn.Flatten()
    self.global_pool = nn.AdaptiveMaxPool1d(1) #Reduces the 128 values to 1 only
    self.fc = nn.Linear(128,1)

  def forward(self, x):#Input SIze: (32,64,39) for 1 batch of 32 words, 64 characters positions each 39 encoding values
    x = x.permute(0,2,1) #new Size: (32,39,64) | Since we want the data to be (batch, channels, sequence length)

    x = self.conv1(x) #new size: (32, 64, 64) | Here the size of 1 filter is 39x3, that is going through the whole vector encoding of 3 characters nex to each other
      #And hence to go from 39-> 64 there are 64 filters each with their paramters going through the matrix
      
    x = self.pool(self.relu(x)) #new size:(32,64,32) | Making the relu then the pooling in 1 line
    x = self.conv2(x) #new size: (32, 128, 32)
    x = self.relu(x)
    x = self.global_pool(x) #new size: (32, 128, 1) | Takes the single MAX value per feature map (channel)

    x = self.flatten(x) #new size: (32, 128)
    x = self.fc(x) #new size: (32, 1) | One score per hostname

    return x.squeeze(1) #new size: (32,) | This shape is just more convineint for binary classificaiton


#Creating a class dataset permits to encode the hostnames only when requested instead
#of doing everything at once which will cost way too much memory (about 1.5GB)
class HostnameDataset(Dataset):
  def __init__(self, df):
    self.hostnames = df["hostname"].astype(str).tolist()
    self.labels = df["is_phishing"].astype("float32").to_numpy()

  def __len__(self):
    return len(self.hostnames)

  def __getitem__(self, idx):
    encoded = encode_hostname(self.hostnames[idx])

    X = torch.from_numpy(encoded)
    y = torch.tensor(self.labels[idx], dtype=torch.float32)

    return X, y









def always_legitimate(n_rows: int) -> np.ndarray:
    """Scores for the trivial baseline: 0.0 for every row.

    With every score tied at 0, no threshold can separate fraud from
    legitimate. Under your track's metric that reads as "catches nothing"
    (or, on Track 1, "blocks everything to catch 85%"). Under accuracy it
    reads as 99% on most tracks. Both are correct, and that's the point.
    """
    return np.zeros(n_rows, dtype="float32")


# TODO D2.1: a simple baseline model (logistic regression, a small tree, or
# a rule), trained on your training split, scored on validation. Save it
# small enough to commit under models/ if the demo will use it.

# TODO D2.2: your main model. Put training in a function so a teammate can
# rerun it from a notebook, and log every run to experiments/log.csv.
