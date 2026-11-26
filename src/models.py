"""Models. The trivial baseline is provided; everything else is yours (D2).

The trivial baseline calls every row legitimate. Its purpose is to be scored
with your metric and with accuracy, side by side, so that the gap is on the
page before you train anything real (D1.5).
"""

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset
from src.features import encode_hostname, encode_hostname_ids
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier


import time
from pathlib import Path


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

#DECISION TREE
def build_decision_tree(max_depth=10):
    return DecisionTreeClassifier(
        max_depth=max_depth,
        class_weight="balanced",
        random_state=42
    )


#LOGISTIC REGRESSION

def build_logistic_regression():
    return LogisticRegression(
        C=10.0, #It penalizes the weigth going too far from it (a low C prevents overfitting)
        max_iter=1000, #It penalizes the weigth going too far from it (a low C prevents overfitting)
        solver="lbfgs" #This is the optimizer used
    )

# TODO D2.2: your main model. Put training in a function so a teammate can
# rerun it from a notebook, and log every run to experiments/log.csv.


class CharCNNEmbedding(nn.Module):
    def __init__(self, vocab_size=40, embedding_dim=16):
        super().__init__()

        self.embedding = nn.Embedding(
            num_embeddings=vocab_size,
            embedding_dim=embedding_dim,
            padding_idx=0
        )

        self.conv1 = nn.Conv1d(
            in_channels=embedding_dim,
            out_channels=64,
            kernel_size=3,
            padding=1
        )

        self.relu = nn.ReLU()
        self.pool = nn.MaxPool1d(kernel_size=2)
        self.conv2 = nn.Conv1d(64, 128, kernel_size=3, padding=1)
        self.global_pool = nn.AdaptiveMaxPool1d(1)
        self.flatten = nn.Flatten()
        self.fc = nn.Linear(128, 1)

    def forward(self,x): #Input: (32, 64) #Each character and their index
      x = self.embedding(x) #Output: (32, 64, 16) #The 16 paramter of each charcter
      x = x.permute(0,2,1) #Output: (32, 16, 64)
      
      x = self.conv1(x) #Output: (32, 64, 64)
      x = self.pool(self.relu(x)) #output: (32, 64, 32)
      x = self.conv2(x) #Output: (32, 128, 32)
      x = self.relu(x)  #output: (32, 128, 32)

      x = self.global_pool(x) #Output: (32, 128, 1)
      x = self.flatten(x) #Output: (32, 128)
      x = self.fc(x) #Output: (32, 1)

      return x.squeeze(1) #OUtput (32,)


#DATASET FUNCTION FOR CHARCNNEmbedding---------

class HostnameEmbeddingDataset(Dataset):
  def __init__(self, df):
    self.hostnames = df["hostname"].astype(str).tolist()
    self.labels = df["is_phishing"].astype("float32").to_numpy()

  def __len__(self):
    return len(self.hostnames)

  def __getitem__(self, idx):
    encoded = encode_hostname_ids(self.hostnames[idx])

    X = torch.from_numpy(encoded)
    y = torch.tensor(self.labels[idx], dtype=torch.float32)

    return X, y



#-------CHARACTER-CNN ----------------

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

    self.conv3 = nn.Conv1d(
      in_channels= 128, 
      out_channels=128, 
      kernel_size= 3, 
      padding=1
    )

    self.dropout = nn.Dropout(p=0.3)
    self.flatten = nn.Flatten()
    self.global_pool = nn.AdaptiveMaxPool1d(1) #Reduces the 128 values to 1 only
    self.fc = nn.Sequential(
      nn.Linear(128, 64),
      nn.ReLU(),
      nn.Linear(64, 1)
    )

  def forward(self, x):#Input SIze: (32,64,39) for 1 batch of 32 words, 64 characters positions each 39 encoding values
    x = x.permute(0,2,1) #new Size: (32,39,64) | Since we want the data to be (batch, channels, sequence length)

    x = self.conv1(x) #new size: (32, 64, 64) | Here the size of 1 filter is 39x3, that is going through the whole vector encoding of 3 characters nex to each other
      #And hence to go from 39-> 64 there are 64 filters each with their paramters going through the matrix
      
    x = self.pool(self.relu(x)) #new size:(32,64,32) | Making the relu then the pooling in 1 line
    x = self.conv2(x) #new size: (32, 128, 32)
    x = self.relu(x)
    x = self.relu(self.conv3(x)) #new size: (32, 128, 32)

    x = self.global_pool(x) #new size: (32, 128, 1) | Takes the single MAX value per feature map (channel)
    x = self.flatten(x) #new size: (32, 128)
    
    x = self.dropout(x)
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


#GENERAL TRAINING FUNCTION

def train_char_cnn(
    model, train_loader, valid_loader,
    optimizer, criterion, device,
    epochs=5, checkpoint_path="models/best_char_cnn.pth", patience = 3
):
    best_valid_loss = float("inf")
    epochs_without_improvement = 0

    history = {
        "train_loss": [],
        "train_accuracy": [],
        "valid_loss": [],
        "valid_accuracy": [],
        "epoch_time": []
    }

    Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)

    for epoch in range(epochs):
        start_time = time.perf_counter()

        # -------- TRAINING --------
        model.train()

        total_train_loss = 0.0
        train_correct = 0
        train_samples = 0

        for X_batch, y_batch in train_loader:
            X_batch = X_batch.to(device)
            y_batch = y_batch.to(device)

            optimizer.zero_grad()

            logits = model(X_batch)
            loss = criterion(logits, y_batch)

            loss.backward()
            optimizer.step()

            total_train_loss += loss.item() * X_batch.size(0)

            # A logit >= 0 predicts phishing (probability >= 0.5)
            predictions = (logits >= 0).float()
            train_correct += (predictions == y_batch).sum().item()
            train_samples += y_batch.size(0)

        avg_train_loss = total_train_loss / train_samples
        train_accuracy = train_correct / train_samples

        # -------- VALIDATION --------
        model.eval()

        total_valid_loss = 0.0
        valid_correct = 0
        valid_samples = 0

        with torch.no_grad():
            for X_batch, y_batch in valid_loader:
                X_batch = X_batch.to(device)
                y_batch = y_batch.to(device)

                logits = model(X_batch)
                loss = criterion(logits, y_batch)

                total_valid_loss += loss.item() * X_batch.size(0)

                predictions = (logits >= 0).float()
                valid_correct += (predictions == y_batch).sum().item()
                valid_samples += y_batch.size(0)

        avg_valid_loss = total_valid_loss / valid_samples
        valid_accuracy = valid_correct / valid_samples

        # -------- SAVE BEST CHECKPOINT --------
        if avg_valid_loss < best_valid_loss:
            best_valid_loss = avg_valid_loss

            epochs_without_improvement = 0

            torch.save(model.state_dict(), checkpoint_path)

            print(
                f"Best model saved! "
                f"Validation loss: {best_valid_loss:.4f}"
            )

        else:
            epochs_without_improvement += 1
        # -------- RECORD RESULTS --------
        if device.type == "cuda":
            torch.cuda.synchronize()

        epoch_time = time.perf_counter() - start_time

        history["train_loss"].append(avg_train_loss)
        history["train_accuracy"].append(train_accuracy)
        history["valid_loss"].append(avg_valid_loss)
        history["valid_accuracy"].append(valid_accuracy)
        history["epoch_time"].append(epoch_time)

        print(
            f"Epoch {epoch+1}/{epochs} | "
            f"Time: {epoch_time:.1f}s | "
            f"Train Loss: {avg_train_loss:.4f} | "
            f"Train Acc: {train_accuracy:.2%} | "
            f"Valid Loss: {avg_valid_loss:.4f} | "
            f"Valid Acc: {valid_accuracy:.2%}"
        )

        if epochs_without_improvement >= patience:
          print(f"Early stopping at epoch {epoch + 1}")
          break

    # -------- RESTORE BEST MODEL --------
    model.load_state_dict(
        torch.load(checkpoint_path, map_location=device, weights_only=True)
    )

    return model, history