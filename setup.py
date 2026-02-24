#!/usr/bin/env python3
# HazNet — Advanced Linux Network Performance Tuning Tool
# Copyright (c) 2025-2026 Hazza. All rights reserved.
# Licensed under the MIT License. See LICENSE.md for details.
#
# Legacy setup.py — pyproject.toml is the primary build config.
# This file exists for compatibility with older pip/setuptools.

from setuptools import setup, find_packages

setup(
    name="haznet",
    version="1.0.0",
    description="HazNet — Advanced Linux Network Performance Tuning Tool",
    author="Hazza",
    license="MIT",
    packages=find_packages(),
    python_requires=">=3.10",
    install_requires=[
        "PyQt6",
    ],
    entry_points={
        "console_scripts": [
            "haznet=haznet.main:main",
            "haznet-gui=haznet.gui:main",
        ],
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "Operating System :: POSIX :: Linux",
        "Environment :: Console :: Curses",
        "Topic :: System :: Networking",
    ],
)
