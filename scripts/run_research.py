from pathlib import Path
from cbpm.research import run_all
if __name__ == "__main__":
    rep = run_all(Path(__file__).resolve().parents[1] / "reports")
    print("Champion:", rep["champion"])
