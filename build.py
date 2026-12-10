# -*- coding: utf-8 -*-
"""Kylin V10 x86_64 / ARM64 portable build driver.

Run from this directory after copying VM images and source projects.
Only standard-library Python and the system `ssh`, `scp`, `tar` are required.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))


def load_config(path):
    with open(path, 'r', encoding='utf-8') as handle:
        cfg = json.load(handle)
    cfg.setdefault('vm', {})
    cfg.setdefault('projects', {})
    return cfg


def check_config(cfg):
    errors = []
    for name, project in cfg.get('projects', {}).items():
        for key in ('source', 'spec', 'binary', 'package_name'):
            if not project.get(key):
                errors.append('projects.%s.%s 不能为空' % (name, key))
        if not os.path.isdir(project.get('source', '')):
            errors.append('projects.%s.source 不存在：%s' % (name, project.get('source')))
    for arch, vm in cfg.get('vm', {}).items():
        for key in ('qemu', 'image', 'port'):
            if not vm.get(key):
                errors.append('vm.%s.%s 不能为空' % (arch, key))
        if not os.path.isfile(vm.get('qemu', '')):
            errors.append('vm.%s.qemu 不存在：%s' % (arch, vm.get('qemu')))
        if not os.path.isfile(vm.get('image', '')):
            errors.append('vm.%s.image 不存在：%s' % (arch, vm.get('image')))
    return errors


def ssh_base(vm, cfg):
    ssh = cfg.get('ssh', {})
    return [
        'ssh', '-p', str(vm['port']), '-i', ssh.get('key', ''),
        '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
        '-o', 'ConnectTimeout=5', '%s@%s' % (ssh.get('user', 'builder'), ssh.get('host', '127.0.0.1')),
    ]


def scp_base(vm, cfg):
    ssh = cfg.get('ssh', {})
    return [
        'scp', '-P', str(vm['port']), '-i', ssh.get('key', ''),
        '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
    ]


def wait_ssh(vm, cfg, timeout=180):
    command = ssh_base(vm, cfg) + ['echo ready']
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            result = subprocess.run(command, capture_output=True, timeout=10)
            if result.returncode == 0:
                return True
        except Exception:
            pass
        time.sleep(3)
    return False


def qemu_command(arch, vm):
    command = [vm['qemu']]
    if arch == 'arm':
        command += ['-M', 'virt', '-cpu', 'cortex-a72']
    if vm.get('qemu_data'):
        command += ['-L', vm['qemu_data']]
    command += ['-m', str(vm.get('memory', 4096)), '-smp', str(vm.get('smp', 4))]
    if arch == 'arm':
        command += ['-drive', 'file=%s,format=%s,if=virtio' % (vm['image'], vm.get('format', 'qcow2'))]
        command += ['-netdev', 'user,id=n1,hostfwd=tcp::%s-:22' % vm['port']]
        command += ['-device', 'virtio-net-pci,netdev=n1']
        command += ['-bios', vm['bios']]
    else:
        command += ['-drive', 'file=%s,format=%s,media=disk' % (vm['image'], vm.get('format', 'qcow2'))]
        command += ['-netdev', 'user,id=n1,hostfwd=tcp::%s-:22' % vm['port']]
        command += ['-device', '%s,netdev=n1' % vm.get('nic', 'e1000')]
        command += ['-display', 'none']
    if vm.get('serial'):
        command += ['-serial', 'file:%s' % vm['serial']]
    return command


def start_vm(arch, vm):
    os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
    log_path = os.path.join(ROOT, 'logs', 'qemu_%s.log' % arch)
    log = open(log_path, 'ab')
    proc = subprocess.Popen(qemu_command(arch, vm), stdout=log, stderr=log,
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0)
    return proc, log


def source_tar(project, destination):
    source = project['source']
    exclude = ['--exclude=.git', '--exclude=build', '--exclude=dist*', '--exclude=__pycache__',
               '--exclude=*.pyc']
    subprocess.run(['tar'] + exclude + ['-czf', destination, '-C', source, '.'], check=True)


def remote_build(arch, vm, project, cfg):
    user = cfg.get('ssh', {}).get('user', 'builder')
    home = '/home/' + user
    name = project.get('remote_dir') or ('kylin-' + os.path.basename(project['source']))
    remote = home + '/kylin-builds/' + name
    archive_remote = home + '/kylin-builds-source.tar.gz'
    ssh = ssh_base(vm, cfg)
    scp = scp_base(vm, cfg)
    ssh_user_host = '%s@%s' % (user, cfg.get('ssh', {}).get('host', '127.0.0.1'))
    with tempfile.TemporaryDirectory() as temp:
        archive = os.path.join(temp, 'source.tar.gz')
        source_tar(project, archive)
        subprocess.run(scp + [archive, ssh_user_host + ':' + archive_remote], check=True)
    subprocess.run(ssh + ['rm -rf %s; mkdir -p %s; tar xzf %s -C %s'
                          % (remote, remote, archive_remote, remote)], check=True)
    installer = project.get('installer') or (
        '~/v37/bin/pyinstaller' if arch == 'x86' else '/opt/py38/bin/python3 -m PyInstaller')
    command = 'cd %s && %s --noconfirm --clean %s' % (remote, installer, project['spec'])
    result = subprocess.run(ssh + [command], text=True)
    if result.returncode != 0:
        raise RuntimeError('%s 构建失败，退出码 %s' % (arch, result.returncode))
    # 远端改成 ASCII 文件名，避免 Windows scp 对中文远端的协议校验失败
    ascii_name = '.kylin-package.bin'
    subprocess.run(ssh + ['mv -f %s/dist/%s %s/dist/%s'
                          % (remote, project['binary'], remote, ascii_name)], check=True)
    return remote


def download_binary(arch, vm, remote, project, cfg, destination):
    scp = scp_base(vm, cfg)
    ssh_user_host = '%s@%s' % (cfg.get('ssh', {}).get('user', 'builder'),
                               cfg.get('ssh', {}).get('host', '127.0.0.1'))
    binary = project['binary']
    ascii_name = project.get('remote_binary') or '.kylin-package.bin'
    subprocess.run(scp + ['%s:%s/dist/%s' % (ssh_user_host, remote, ascii_name), destination],
                   check=True)
    return destination


def make_portable(project, binary, arch, output_dir):
    folder = '%s_%s' % (project['package_name'], arch)
    target = os.path.join(output_dir, folder)
    os.makedirs(target, exist_ok=True)
    shutil.copy2(binary, os.path.join(target, os.path.basename(binary)))
    icon = project.get('icon')
    if icon and os.path.isfile(icon):
        shutil.copy2(icon, os.path.join(target, os.path.basename(icon)))
    with open(os.path.join(target, '使用说明.txt'), 'w', encoding='utf-8') as handle:
        handle.write('麒麟 V10 %s 便携版\n首次运行前请确认程序可执行权限。\n' % arch)
    zip_path = os.path.join(output_dir, folder + '.zip')
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for base, _dirs, files in os.walk(target):
            for item in files:
                path = os.path.join(base, item)
                archive.write(path, os.path.relpath(path, output_dir))
    return zip_path


def build_project(arch, project_name, cfg, skip_vm=False, keep_vm=False):
    project = cfg['projects'][project_name]
    vm = cfg['vm'][arch]
    proc = None
    log = None
    if not skip_vm:
        proc, log = start_vm(arch, vm)
    try:
        if not wait_ssh(vm, cfg):
            raise RuntimeError('%s SSH 未就绪，检查虚拟机镜像和端口' % arch)
        remote = remote_build(arch, vm, project, cfg)
        temp_dir = os.path.join(ROOT, 'out', arch)
        os.makedirs(temp_dir, exist_ok=True)
        binary = download_binary(arch, vm, remote, project, cfg,
                                 os.path.join(temp_dir, project['binary']))
        os.chmod(binary, 0o755)
        zip_path = make_portable(project, binary, arch, os.path.join(ROOT, 'out'))
        print('OK %s %s: %s' % (project_name, arch, zip_path))
        return zip_path
    finally:
        if proc is not None and not keep_vm:
            proc.terminate()
            if log:
                log.close()


def main():
    parser = argparse.ArgumentParser(description='Kylin V10 portable builder')
    parser.add_argument('--config', default=os.path.join(ROOT, 'config.json'))
    parser.add_argument('--project', help='projects key in config')
    parser.add_argument('--arch', choices=['x86', 'arm', 'all'], default='all')
    parser.add_argument('--skip-vm', action='store_true', help='VMs already running')
    parser.add_argument('--keep-vm', action='store_true')
    parser.add_argument('--check', action='store_true', help='only validate config')
    args = parser.parse_args()
    cfg = load_config(args.config)
    errors = check_config(cfg)
    if args.check:
        print('\n'.join(errors) if errors else 'config OK')
        return 1 if errors else 0
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 1
    archs = ['x86', 'arm'] if args.arch == 'all' else [args.arch]
    for arch in archs:
        build_project(arch, args.project, cfg, args.skip_vm, args.keep_vm)
    return 0


if __name__ == '__main__':
    sys.exit(main())
