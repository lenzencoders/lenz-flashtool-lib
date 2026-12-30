"""

LENZ FlashTool testing package

Provides testing utilities for lenz_flashtool.

Author:
    LENZ ENCODERS, 2020-2026
"""

#
# r'''
#  _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
# | |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
# | |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
# | |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
# |_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/
# '''

from .mock_flashtool import MockFlashTool
from .simulated_port import SimulatedEncoder, SimulatedPort, sample_firmware

__all__ = [
    'MockFlashTool',
    'SimulatedEncoder',
    'SimulatedPort',
    'sample_firmware',
]
