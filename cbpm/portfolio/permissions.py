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
class CapitalPolicy:
    """Vorgabe des Nutzers (08.12.2026): Das Portfolio besteht nur aus vorhandenen Coins, es kommt KEIN neues Kapital
    hinzu. Erlaubt ist nach Freigabe nur Tauschen: Jeder Kauf muss aus Erlösen eigener Verkäufe finanziert sein.
    EUR/USDC dürfen dabei nur als Zwischenschritt bzw. Parkposition des Tauschs dienen (z. B. Regime-Overlay)."""
    new_capital_allowed: bool = False  # keine Einzahlungen, keine Käufe mit frischem Geld
    funding: str = "self_financed"  # Käufe nur aus Verkaufserlösen des Portfolios
    swap_via: tuple = ("EUR", "USDC")  # zulässige Zwischen-/Parkwährungen


@dataclass
class Permissions:
    frozen: bool = True  # globaler Schutz: bis zur Freigabe darf das Bestandsportfolio NICHT verändert werden
    coins: dict[str, CoinPermission] = field(default_factory=dict)
    capital: CapitalPolicy = field(default_factory=CapitalPolicy)

    def may_buy(self, asset: str, eur_amount: float, proceeds_available_eur: float) -> tuple[bool, str]:
        """Kauf nur als zweite Hälfte eines Tauschs: gedeckt durch bereits erzielte Verkaufserlöse im Portfolio."""
        if self.frozen:
            return False, "Bestandsportfolio eingefroren (keine Freigabe)"
        if eur_amount <= 0:
            return False, "ungültiger Betrag"
        if not self.capital.new_capital_allowed and eur_amount > proceeds_available_eur + 1e-9:
            return False, (f"kein neues Kapital erlaubt: Kauf {eur_amount:.2f} € übersteigt verfügbare Verkaufserlöse "
                           f"{proceeds_available_eur:.2f} € – nur Tausch zulässig")
        return True, "ok (selbst finanziert)"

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
        path.write_text(json.dumps({"frozen": self.frozen, "capital": asdict(self.capital),
                                    "coins": {k: asdict(v) for k, v in self.coins.items()}}, indent=2, ensure_ascii=False))

    @classmethod
    def load(cls, path: Path = PATH) -> "Permissions":
        if not path.exists():
            return cls()
        d = json.loads(path.read_text())
        cap = d.get("capital") or {}
        if "swap_via" in cap:
            cap["swap_via"] = tuple(cap["swap_via"])
        return cls(d.get("frozen", True), {k: CoinPermission(**v) for k, v in d.get("coins", {}).items()}, CapitalPolicy(**cap))
