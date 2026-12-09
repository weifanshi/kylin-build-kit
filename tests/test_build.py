# -*- coding: utf-8 -*-
import json
import os
import tempfile
import unittest
import zipfile

import build

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BuildKitTests(unittest.TestCase):
    def test_example_config_parses(self):
        cfg = build.load_config(os.path.join(ROOT, 'config.example.json'))
        self.assertIn('x86', cfg['vm'])
        self.assertIn('arm', cfg['vm'])
        self.assertIn('asset', cfg['projects'])

    def test_missing_image_is_reported(self):
        cfg = {
            'ssh': {},
            'vm': {'x86': {'qemu': 'qemu.exe', 'image': 'missing.img', 'port': 2224}},
            'projects': {'demo': {'source': 'missing-src', 'spec': 'a.spec',
                                   'binary': 'a', 'package_name': 'a'}},
        }
        errors = build.check_config(cfg)
        self.assertTrue(any('不存在' in item for item in errors))

    def test_portable_zip_contains_binary_and_readme(self):
        project = {'package_name': 'demo', 'icon': ''}
        with tempfile.TemporaryDirectory() as folder:
            binary = os.path.join(folder, 'demo.bin')
            with open(binary, 'wb') as handle:
                handle.write(b'x')
            zip_path = build.make_portable(project, binary, 'x86', folder)
            with zipfile.ZipFile(zip_path) as archive:
                names = archive.namelist()
            self.assertTrue(any(name.endswith('demo.bin') for name in names))
            self.assertTrue(any(name.endswith('使用说明.txt') for name in names))


if __name__ == '__main__':
    unittest.main()
