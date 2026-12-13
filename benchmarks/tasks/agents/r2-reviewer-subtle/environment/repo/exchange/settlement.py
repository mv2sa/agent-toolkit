import json
from decimal import Decimal
from pathlib import Path
from .models import Fill


def export_settlement_batch(fills: list[Fill], dest: Path) -> dict:
    raise NotImplementedError
