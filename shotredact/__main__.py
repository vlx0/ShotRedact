import os

from .instance import claim
from .ui import App

if __name__ == '__main__':
    if os.name != 'nt':
        raise SystemExit('ShotRedact requires Windows.')
    claim()
    App().mainloop()
