"""Train a Pushkara Mitra YOLO detector after preparing a labelled YOLO-format dataset.
Usage: python train_model.py --data dataset/data.yaml --epochs 60 --imgsz 640
"""
import argparse
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--data', default='dataset/data.yaml')
    p.add_argument('--epochs', type=int, default=60)
    p.add_argument('--imgsz', type=int, default=640)
    p.add_argument('--model', default='yolo11n.pt', help='base weights to fine-tune')
    a = p.parse_args()
    if not Path(a.data).is_file():
        raise SystemExit(f'Dataset file not found: {a.data}. Copy dataset/data.yaml.example to dataset/data.yaml first.')
    from ultralytics import YOLO
    model = YOLO(a.model)
    model.train(data=a.data, epochs=a.epochs, imgsz=a.imgsz, project='runs/pushkara_mitra', name='infrastructure')
    best = Path(model.trainer.save_dir) / 'weights' / 'best.pt'
    print(f'Training complete. Put this in your .env file:\nCW_MODEL_PATH={best.resolve()}')


if __name__ == '__main__':
    main()
