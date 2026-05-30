"""
ai_models/cnn_pattern/train.py

Training pipeline for the chart pattern CNN.

Steps:
  1. Generate synthetic training data (SyntheticPatternGenerator)
  2. Augment with real historical chart images (if available)
  3. Train EfficientNet-B0 with mixed precision
  4. Evaluate on held-out validation set
  5. Save best checkpoint + feature stats

Usage:
    python -m ai_models.cnn_pattern.train \
        --epochs 50 \
        --batch-size 32 \
        --synthetic-per-class 500 \
        --real-data-dir data/chart_images/ \
        --output ai_models/cnn_pattern/best_model.pth
"""

import argparse
import random
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader, random_split
from torchvision import transforms
from PIL import Image
from sklearn.metrics import classification_report
from loguru import logger

from ai_models.cnn_pattern.model import (
    ChartPatternCNN, CandlestickRenderer, SyntheticPatternGenerator,
    PATTERNS, PatternResult
)


# ── Dataset ───────────────────────────────────────────────────────────────────

class ChartPatternDataset(Dataset):
    """
    Holds (PIL Image, label_index) pairs.
    Supports on-the-fly augmentation.
    """

    AUGMENT = transforms.Compose([
        transforms.RandomHorizontalFlip(p=0.0),   # Don't flip — breaks pattern geometry
        transforms.ColorJitter(brightness=0.2, contrast=0.2),
        transforms.RandomAffine(degrees=0, translate=(0.02, 0.02)),
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.485, 0.456, 0.406],
                             std=[0.229, 0.224, 0.225]),
    ])

    EVAL = transforms.Compose([
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.485, 0.456, 0.406],
                             std=[0.229, 0.224, 0.225]),
    ])

    def __init__(self, samples: list[tuple], augment: bool = True):
        self.samples = samples  # [(PIL Image, label_idx), ...]
        self.transform = self.AUGMENT if augment else self.EVAL

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        img, label = self.samples[idx]
        return self.transform(img), label


def build_synthetic_dataset(samples_per_class: int = 500) -> list:
    """Generate synthetic chart images for all pattern classes."""
    generator = SyntheticPatternGenerator()
    renderer = CandlestickRenderer()
    samples = []

    for pattern in PATTERNS:
        label_idx = PATTERNS.index(pattern)
        logger.info(f"Generating {samples_per_class} samples for: {pattern}")

        for _ in range(samples_per_class):
            try:
                df, _ = generator.generate(pattern)
                img = renderer.render(df)
                samples.append((img, label_idx))
            except Exception as e:
                logger.warning(f"Failed to generate {pattern} sample: {e}")

    random.shuffle(samples)
    return samples


def load_real_dataset(data_dir: str) -> list:
    """
    Load real chart images from disk.
    Expected structure:
        data_dir/
            head_and_shoulders/img001.png
            double_top/img001.png
            ...
    """
    samples = []
    data_path = Path(data_dir)
    if not data_path.exists():
        logger.warning(f"Real data directory not found: {data_dir}")
        return samples

    for pattern in PATTERNS:
        pattern_dir = data_path / pattern
        if not pattern_dir.exists():
            continue
        label_idx = PATTERNS.index(pattern)
        for img_path in pattern_dir.glob("*.png"):
            try:
                img = Image.open(img_path).convert("RGB")
                samples.append((img, label_idx))
            except Exception:
                pass

    logger.info(f"Loaded {len(samples)} real chart images from {data_dir}")
    return samples


# ── Trainer ───────────────────────────────────────────────────────────────────

class Trainer:
    def __init__(self, args):
        self.args = args
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        logger.info(f"Training on: {self.device}")

        self.model = ChartPatternCNN(
            num_classes=len(PATTERNS),
            pretrained=True
        ).to(self.device)

        # Class-weighted loss to handle imbalance (no_pattern is over-represented)
        class_weights = torch.ones(len(PATTERNS))
        class_weights[0] = 0.5  # Downweight "no_pattern"
        self.criterion = nn.CrossEntropyLoss(
            weight=class_weights.to(self.device),
            label_smoothing=0.1
        )

        self.optimizer = torch.optim.AdamW(
            self.model.parameters(), lr=1e-4, weight_decay=1e-2
        )
        self.scaler = torch.cuda.amp.GradScaler(enabled=self.device.type == "cuda")
        self.best_val_acc = 0.0

    def train(self, train_loader, val_loader):
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
            self.optimizer, T_max=self.args.epochs
        )

        for epoch in range(1, self.args.epochs + 1):
            train_loss, train_acc = self._epoch(train_loader, training=True)
            val_loss, val_acc = self._epoch(val_loader, training=False)
            scheduler.step()

            logger.info(
                f"Epoch {epoch:3d}/{self.args.epochs} | "
                f"Train loss {train_loss:.4f} acc {train_acc:.1f}% | "
                f"Val loss {val_loss:.4f} acc {val_acc:.1f}%"
            )

            if val_acc > self.best_val_acc:
                self.best_val_acc = val_acc
                self._save_checkpoint(epoch, val_acc)
                logger.info(f"  New best model saved (val_acc={val_acc:.1f}%)")

        logger.success(f"Training complete. Best val accuracy: {self.best_val_acc:.1f}%")

    def _epoch(self, loader, training: bool):
        self.model.train(training)
        total_loss, correct, total = 0.0, 0, 0

        with torch.set_grad_enabled(training):
            for imgs, labels in loader:
                imgs = imgs.to(self.device)
                labels = labels.to(self.device)

                with torch.cuda.amp.autocast(enabled=self.device.type == "cuda"):
                    logits = self.model(imgs)
                    loss = self.criterion(logits, labels)

                if training:
                    self.optimizer.zero_grad()
                    self.scaler.scale(loss).backward()
                    self.scaler.unscale_(self.optimizer)
                    torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                    self.scaler.step(self.optimizer)
                    self.scaler.update()

                total_loss += loss.item() * len(labels)
                correct += (logits.argmax(1) == labels).sum().item()
                total += len(labels)

        return total_loss / total, 100 * correct / total

    def evaluate(self, loader):
        """Detailed per-class evaluation report."""
        self.model.eval()
        all_preds, all_labels = [], []

        with torch.no_grad():
            for imgs, labels in loader:
                imgs = imgs.to(self.device)
                preds = self.model(imgs).argmax(1).cpu().numpy()
                all_preds.extend(preds)
                all_labels.extend(labels.numpy())

        print("\nPer-class classification report:")
        print(classification_report(all_labels, all_preds, target_names=PATTERNS))

    def _save_checkpoint(self, epoch: int, val_acc: float):
        out_path = Path(self.args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        torch.save({
            "epoch": epoch,
            "model_state_dict": self.model.state_dict(),
            "optimizer_state_dict": self.optimizer.state_dict(),
            "val_acc": val_acc,
            "patterns": PATTERNS,
        }, out_path)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Train chart pattern CNN")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--synthetic-per-class", type=int, default=500)
    parser.add_argument("--real-data-dir", type=str, default="data/chart_images")
    parser.add_argument("--output", type=str, default="ai_models/cnn_pattern/best_model.pth")
    parser.add_argument("--val-split", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)

    # Build dataset
    logger.info("Building training dataset...")
    samples = build_synthetic_dataset(args.synthetic_per_class)
    real_samples = load_real_dataset(args.real_data_dir)
    samples.extend(real_samples)

    logger.info(f"Total samples: {len(samples)} across {len(PATTERNS)} classes")

    # Train/val split
    val_size = int(len(samples) * args.val_split)
    train_size = len(samples) - val_size

    train_ds = ChartPatternDataset(samples[:train_size], augment=True)
    val_ds = ChartPatternDataset(samples[train_size:], augment=False)

    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True,
                               num_workers=4, pin_memory=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False,
                             num_workers=4, pin_memory=True)

    # Train
    trainer = Trainer(args)
    trainer.train(train_loader, val_loader)
    trainer.evaluate(val_loader)


if __name__ == "__main__":
    main()
