"""Operator entry point."""
import argparse
from .config import load_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    load_config(args.config)
