import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "custom_nodes")]

from comfy.cli_args import args

args.cpu = args.cpu or not torch.cuda.is_available()
