"""Helpers for building a YOLO training set (standard library only).

  python prepare_dataset.py init                       create dataset/civicwatch_data/ folders + dataset/data.yaml
  python prepare_dataset.py split --src my_labelled    split a folder of images + .txt labels into train/val
  python prepare_dataset.py check                      validate the dataset before training

Workflow: 1) export photos from the Authority dashboard (or collect your own)  2) label boxes with a free tool
(Roboflow, CVAT or LabelImg) and export in "YOLO" format  3) run `split`, then `check`, then train_model.py.
Class order is defined in CLASSES below and MUST match what you use while labelling.
"""
import argparse
import random
import shutil
from pathlib import Path

CLASSES = ['pothole', 'garbage', 'waterlogging', 'damaged_streetlight', 'damaged_public_facility']
ROOT = Path(__file__).resolve().parent / 'dataset'
DATA = ROOT / 'civicwatch_data'
IMG_EXT = {'.jpg', '.jpeg', '.png', '.webp'}


def init(_):
    for sub in ('images/train', 'images/val', 'labels/train', 'labels/val'):
        (DATA / sub).mkdir(parents=True, exist_ok=True)
    names = '\n'.join(f'  {i}: {n}' for i, n in enumerate(CLASSES))
    (ROOT / 'data.yaml').write_text(
        f"path: {DATA.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n{names}\n", encoding='utf-8')
    print(f'Created {DATA} and {ROOT / "data.yaml"}\nClasses: {", ".join(f"{i}={n}" for i, n in enumerate(CLASSES))}')


def split(a):
    src = Path(a.src)
    imgs = sorted(p for p in src.rglob('*') if p.suffix.lower() in IMG_EXT)
    pairs = [(i, i.with_suffix('.txt')) for i in imgs if i.with_suffix('.txt').is_file()]
    if not pairs:
        raise SystemExit(f'No image + .txt label pairs found in {src}. Label your images first (YOLO format).')
    random.Random(42).shuffle(pairs)
    n_val = max(1, int(len(pairs) * a.val)) if len(pairs) > 1 else 0
    init(None)
    for k, (img, lab) in enumerate(pairs):
        part = 'val' if k < n_val else 'train'
        shutil.copy2(img, DATA / 'images' / part / img.name)
        shutil.copy2(lab, DATA / 'labels' / part / lab.name)
    print(f'Copied {len(pairs)} labelled images: {len(pairs) - n_val} train / {n_val} val. Skipped {len(imgs) - len(pairs)} without labels.')


def check(_):
    problems, counts, n_img = [], {i: 0 for i in range(len(CLASSES))}, {}
    for part in ('train', 'val'):
        imgs = [p for p in (DATA / 'images' / part).glob('*') if p.suffix.lower() in IMG_EXT] if (DATA / 'images' / part).is_dir() else []
        n_img[part] = len(imgs)
        for img in imgs:
            lab = DATA / 'labels' / part / (img.stem + '.txt')
            if not lab.is_file():
                problems.append(f'{part}/{img.name}: no label file (use an empty .txt for photos with no issue)')
                continue
            for ln, line in enumerate(lab.read_text().splitlines(), 1):
                f = line.split()
                if not f:
                    continue
                try:
                    cls = int(f[0]); vals = [float(x) for x in f[1:]]
                except ValueError:
                    problems.append(f'{lab.name}:{ln}: not numbers'); continue
                if len(vals) != 4 or not all(0 <= v <= 1 for v in vals):
                    problems.append(f'{lab.name}:{ln}: expected "class x y w h" with values between 0 and 1')
                elif cls not in counts:
                    problems.append(f'{lab.name}:{ln}: class id {cls} is not in 0..{len(CLASSES) - 1}')
                else:
                    counts[cls] += 1
    print(f"Images: train={n_img.get('train', 0)}  val={n_img.get('val', 0)}")
    for i, name in enumerate(CLASSES):
        flag = '' if counts[i] >= 100 else '   <-- few examples; aim for at least ~100-300 per class'
        print(f'  {i} {name:<26}{counts[i]:>5} boxes{flag}')
    if n_img.get('val', 0) == 0:
        problems.append('No validation images. Held-out images are required to measure accuracy.')
    print('\nProblems:' if problems else '\nNo structural problems found.')
    for p in problems[:30]:
        print('  -', p)
    if len(problems) > 30:
        print(f'  ... and {len(problems) - 30} more')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('init').set_defaults(fn=init)
    sp = sub.add_parser('split'); sp.add_argument('--src', required=True); sp.add_argument('--val', type=float, default=0.2); sp.set_defaults(fn=split)
    sub.add_parser('check').set_defaults(fn=check)
    a = ap.parse_args(); a.fn(a)
