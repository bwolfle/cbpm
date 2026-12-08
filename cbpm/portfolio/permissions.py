"""Pro-Coin-Berechtigungen für das bestehende Portfolio. Standard: NUR BEOBACHTEN.
Änderungen nur durch den Nutzer (Datei config/portfolio_permissions.json bzw. Dashboard mit Token)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "config" / "portfolio_permissions.json"


@dataclass
class CoinPermission:
    mode: str = "observe"  # observe | hold_long | allow_dca | allow_partial_sell | allow_active | allow_rebalance
    min_holding_qty: float = 0.0  # darf nie unterschritten werden
    max_tradable_share: float = 0.0  # Anteil des Bestands, der gehandelt werden darf
    tax_lock_until_tax_free: bool = True  # keine Verkäufe steuerpflichtiger Lots
    note: str = ""


@dataclass
class Permissions:
    frozen: bool = True  # globaler Schutz: bis zur Freigabe darf das Bestandsportfolio NICHT verändert werden
    coins: dict[str, CoinPermission] = field(default_factory=dict)

    def get(self, asset: str) -> CoinPermission:
        return self.coins.get(asset, CoinPermission())

    def may_sell(self, asset: str, qty: float, holding: float, taxable: bool) -> tuple[bool, str]:
        p = self.get(asset)
        if self.frozen:
            return False, "Bestandsportfolio eingefroren (keine Freigabe)"
        if p.mode in ("observe", "hold_long", "allow_dca"):
            return False, f"Modus '{p.mode}' erlaubt keine Verkäufe"
        if holding - qty < p.min_holding_qty:
            return False, "Mindestbestand würde unterschritten"
        if qty > holding * p.max_tradable_share:
            return False, "über maximal handelbarem Anteil"
        if taxable and p.tax_lock_until_tax_free:
            return False, "steuerliche Verkaufssperre (Lot noch steuerpflichtig)"
        return True, "ok"

    def save(self, path: Path = PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"frozen": self.frozen, "coins": {k: asdict(v) for k, v in self.coins.items()}}, indent=2, ensure_ascii=False))

    @classmethod
    def load(cls, path: Path = PATH) -> "Permissions":
        if not path.exists():
            return cls()
        d = json.loads(path.read_text())
        return cls(d.get("frozen", True), {k: CoinPermission(**v) for k, v in d.get("coins", {}).items()})
