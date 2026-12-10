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

    def test_other_pc_guide_exists(self):
        path = os.path.join(ROOT, 'docs', '另一台电脑打包说明.md')
        self.assertTrue(os.path.isfile(path))
        with open(path, 'r', encoding='utf-8') as handle:
            text = handle.read()
        for phrase in ('build.py --check', 'bionic-amd64.img', 'bionic-arm64.qcow2'):
            self.assertIn(phrase, text)

    def test_missing_image_is_reported(self):
        cfg = {
            'ssh': {},
            'vm': {'x86': {'qemu': 'qemu.exe', 'image': 'missing.img', 'port': 2224}},
            'projects': {'demo': {'source': 'missing-src', 'spec': 'a.spec',
                                   'binary': 'a', 'package_name': 'a'}},
        }
        errors = build.check_config(cfg)
        self.assertTrue(any('不存在' in item for item in errors))

    def test_qemu_command_arch_profiles(self):
        arm = {'qemu': 'qemu-arm.exe', 'image': 'arm.qcow2', 'format': 'qcow2',
               'port': 2222, 'bios': 'bios.fd', 'memory': 4096, 'smp': 4}
        x86 = {'qemu': 'qemu-x86.exe', 'image': 'x86.img', 'format': 'qcow2',
               'port': 2224, 'memory': 4096, 'smp': 4}
        arm_cmd = build.qemu_command('arm', arm)
        x86_cmd = build.qemu_command('x86', x86)
        self.assertIn('virtio-net-pci', ' '.join(arm_cmd))
        self.assertIn('bios.fd', ' '.join(arm_cmd))
        self.assertIn('e1000', ' '.join(x86_cmd))
        self.assertIn('media=disk', ' '.join(x86_cmd))

    def test_portable_zip_contains_binary_and_readme(self):
        project = {'package_name': 'demo', 'icon': ''}
        with tempfile.TemporaryDirectory() as folder:
            binary = os.path.join(folder, 'demo.bin')
            with open(binary, 'wb') as handle:
                handle.write(b'x')
            zip_path = build.make_portable(project, binary, 'x86', folder)
            with zipfile.ZipFile(zip_path) as archive:
                names = archive.namelist()
            self.assertTrue(any(name.endswith('demo_x86_64') for name in names))
            self.assertTrue(any(name.endswith('使用说明.txt') for name in names))


if __name__ == '__main__':
    unittest.main()
