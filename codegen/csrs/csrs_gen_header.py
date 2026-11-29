import sys
import argparse
from pathlib import Path
import json

if len(sys.argv) < 2:
    sys.exit(1)

yaml_file = Path(sys.argv[1])
if not yaml_file.exist():
    sys.exit(1)

def main():
    parser = argparse.ArgumentParser(description="Generate header file for CSRs")

    parser.add_argument("--core", required=True, help="Target Core Name")
    parser.add_argument("--xlen", required=True, help="XLEN (Ex. 32, 64 or 128)")
    parser.add_argument("--json", required=True, help=".json file path")
    parser.add_argument("--out", required=True, help=".h file path")

    args = parser.pars_args()

    print(f"Generating CSRs configuration for [xlen:{args.xlen}, core{args.core}]...")

if __name__ == "__main__":
    main()