# -*- coding: utf-8 -*-
"""程序入口：python main.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from can_host.app import run      # noqa: E402

if __name__ == "__main__":
    run()
