"""Offline plugin fixtures. Configuration and pairing never touch disk or DPAPI."""
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
import os
import tempfile


class Slot:
    def __init__(self):
        self.value = None

    def exists(self):
        return self.value is not None

    def read_bytes(self):
        # Only a pairing revision for the old regression checks.
        return id(self.value)

    def unlink(self, **kwargs):
        self.value = None

    def with_name(self, name):
        return Slot()


class MemoryStore:
    def __init__(self, folder):
        self.folder = folder
        self.file, self.device = Slot(), Slot()

    def load(self):
        return self.file.value

    def save(self, cfg):
        self.file.value = cfg


@contextmanager
def sandbox():
    base = Path(__file__).resolve().parents[1] / 'dist' / 'test-sandbox'
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        folder = Path(tmp)
        env = dict.fromkeys(('APPDATA','LOCALAPPDATA','TEMP','TMP','TMPDIR','CODEX_HOME'), tmp)
        env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1')
        with patch.dict(os.environ, env), patch.object(tempfile, 'tempdir', tmp):
            import pairing, relay, settings_controller, startup
            class MemoryPair(pairing.Pairing):
                def __init__(self, path):
                    self.path = path
                    self.origin, self.key, self.created, self.until = path.value or ('', bytes(32), 0, 0)

                def save(self, origin, key):
                    self.origin, self.key = origin, key
                    self.created = int(pairing.time.time())
                    self.until = self.created + pairing.LIFE
                    self.path.value = (origin, key, self.created, self.until)

                def revoke(self):
                    self.path.unlink()
                    self.__init__(self.path)

            def fixture(data, **kwargs):
                return data

            with (patch('pocket.Pairing', MemoryPair),
                  patch('pocket.Push.load', return_value=None),
                  patch.object(settings_controller, 'Pairing', MemoryPair),
                  patch.object(settings_controller, 'protect', fixture),
                  patch.object(pairing, 'protect', fixture),
                  patch.object(startup, 'status', return_value='off'),
                  patch.object(startup, 'change', side_effect=AssertionError('no registry writes')),
                  patch.object(relay, 'FOLDER', folder)):
                yield folder, MemoryPair
